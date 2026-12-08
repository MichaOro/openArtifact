"""A setting added to a kind that already has nodes, and the mark "changed since publication" (ADR-153).

A published version stores the effective config of its nodes (what they hold plus the default of every setting), and the mark compares the
draft with it. A setting that a kind gains later is therefore in the draft and not in the published version, so every draft that holds a node of
the kind shows as changed until it is published again, although nothing that runs is different. This is wanted: it is how every setting added
so far behaved, and the owner sees the drafts that an update touched. The test says what happens; nothing avoids it.
"""

from __future__ import annotations

import copy
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.graph.node_types import NODE_TYPES, Setting
from openartifact.models import NodeKind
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


@pytest.mark.parametrize("spec", [{}, {"default": "fallback"}])
def test_a_setting_that_a_kind_gains_marks_every_draft_of_the_kind_as_changed(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, spec: dict[str, Any]
) -> None:
    action = _definition(client, "code", code="echo one")
    _publish(client, action)
    assert _read(client, action)["draft_changed"] is False
    _gain(monkeypatch, **spec)
    assert _read(client, action)["draft_changed"] is True, (
        "the draft has the new key (with its default, or null), the published version has not"
    )
    _publish(client, action)
    assert _read(client, action)["draft_changed"] is False, "publishing again takes the key in"


def test_the_value_of_a_setting_is_what_the_config_holds_else_the_default(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _gain(monkeypatch, default="fallback")
    kind = NODE_TYPES[NodeKind.CODE]
    assert kind.value_of({"code": "x"}, "added") == "fallback", "a config stored before the setting"
    assert kind.value_of({"added": "mine"}, "added") == "mine"
    assert kind.value_of({"added": None}, "added") == "fallback"
    assert kind.value_of(None, "nothing") is None


def test_the_settings_of_the_shipped_kinds_are_filled_in_as_before() -> None:
    kind = NODE_TYPES[NodeKind.CODE]
    assert set(kind.effective_config({})) == {s.key for s in kind.config_settings}
