"""The kinds of node are one set in five places (ADR-131, addendum 7): the enum of distribution 0, the manifests, the
registry, the executors and the check constraint of the latest migration. The golden file fixes the set and the node part of
the public contract (the OpenAPI schemas and operations of the nodes), so that opening the kinds cannot change either unseen.

Write the golden file again on purpose with ``UPDATE_FIXTURES=1``."""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.engine.executors import EXECUTORS
from openartifact.graph.manifest import NODES_DIR, read_all
from openartifact.graph.node_types import NODE_TYPES
from openartifact.models import NodeKind

GOLDEN = Path(__file__).parent / "fixtures" / "node_kinds_golden.json"

#: The kinds of distribution 0 when the check constraint of ``graph_nodes.kind`` was removed (0103, ``KINDS`` of ``alembic/versions/0103_open_node_kinds.py``,
#: ADR-131 addendum 7): what the revision before it lists and what its downgrade puts back. Never changes.
KINDS_OF_THE_LAST_CHECK = (
    "trigger",
    "stage",
    "action",
    "complete",
    "output",
    "timer",
    "pipeline",
    "code",
    "http",
    "if",
    "switch",
    "agent",
    "set",
    "mcp_tool",
    "http_tool",
    "code_tool",
    "github",
    "postgres",
    "postgres_tool",
    "artifact",
    "github_tool",
    "sqlite",
    "sqlite_tool",
    "context",
    "handover_tool",
    "openartifact_tool",
    "tavily_tool",
    "keenable_search",
    "script",
    "split_list",
    "join_list",
    "for_each",
    "repeat",
    "workbench",
)
#: The kinds added after 0103, each with the record that adds it (ADR-182 section 3): stored without a check, so the downgrade of 0103 refuses while a node of such a kind
#: is stored.
KINDS_ADDED_SINCE = ("wait_children",)


def _golden() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(GOLDEN.read_text(encoding="utf-8"))
    return data


def _node_contract(spec: dict[str, Any]) -> dict[str, Any]:
    """The node part of the OpenAPI document: the node operations and every schema they use, with its references."""
    operations = {
        f"{method.upper()} {path}": op
        for path, item in spec["paths"].items()
        if "/nodes" in path
        for method, op in item.items()
    }
    schemas = spec["components"]["schemas"]
    found: dict[str, Any] = {}
    todo = re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(operations))
    while todo:
        name = todo.pop()
        if name in found:
            continue
        found[name] = schemas[name]
        todo += re.findall(r'"#/components/schemas/([^"]+)"', json.dumps(schemas[name]))
    return {"operations": operations, "schemas": found}


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def test_the_kinds_of_every_place_are_the_golden_set() -> None:
    golden = _golden()["kinds"]
    assert [k.value for k in NodeKind] == golden
    assert sorted(m.kind for m in read_all(NODES_DIR)) == sorted(golden)
    assert sorted(str(k) for k in NODE_TYPES) == sorted(golden)
    assert sorted(str(k) for k in EXECUTORS) == _golden()["executors"]
    assert set(_golden()["executors"]) <= set(golden)


def test_the_golden_kinds_are_the_kinds_of_the_last_check_and_the_ones_added_since() -> None:
    """The golden set grows only by a kind that is named here, with its record (ADR-182 section 3): the kinds of the last check, never changed, and the
    kinds added since."""
    assert sorted(_golden()["kinds"]) == sorted([*KINDS_OF_THE_LAST_CHECK, *KINDS_ADDED_SINCE])
    assert len(set(KINDS_OF_THE_LAST_CHECK)) == 34


def test_the_check_constraint_of_the_last_migration_that_has_one_lists_the_kinds_it_was_removed_with(
    at_revision: Callable[[str], Path],
) -> None:
    """0103 removed the check (the kinds are open, ADR-131 addendum 7); the revision before it still lists exactly the kinds of distribution 0 of that
    time, which is what the downgrade puts back. A kind added later is no part of it (ADR-182 section 3)."""
    with sqlite3.connect(at_revision("0102")) as conn:
        (sql,) = conn.execute("SELECT sql FROM sqlite_master WHERE name = 'graph_nodes'").fetchone()
    match = re.search(r"ck_graph_nodes_kind\s+CHECK\s*\(kind IN \(([^)]*)\)\)", sql)
    assert match, "the check constraint ck_graph_nodes_kind is not in the table"
    values = re.findall(r"'([^']+)'", match.group(1))
    assert sorted(values) == sorted(KINDS_OF_THE_LAST_CHECK)


def test_the_node_contract_of_the_api_is_the_golden_one(client: TestClient) -> None:
    contract = _node_contract(client.get("/openapi.json").json())
    seen = {"node_contract_sha256": _digest(contract)}
    if os.environ.get("UPDATE_FIXTURES"):
        golden = _golden()
        golden.update(seen)
        GOLDEN.write_text(json.dumps(golden, indent=1) + "\n", encoding="utf-8")
    assert _golden()["node_contract_sha256"] == seen["node_contract_sha256"], (
        "the node part of the OpenAPI document changed; UPDATE_FIXTURES=1 writes it again on purpose"
    )


def test_the_catalogue_of_node_types_is_the_golden_one(client: TestClient) -> None:
    live = client.get("/api/node-types").json()
    if os.environ.get("UPDATE_FIXTURES"):
        golden = _golden()
        golden["node_types_sha256"] = _digest(live)
        GOLDEN.write_text(json.dumps(golden, indent=1) + "\n", encoding="utf-8")
    assert _digest(live) == _golden()["node_types_sha256"], (
        "the answer of /api/node-types changed (tests/fixtures/node-types.json is its readable copy)"
    )


def test_the_kinds_with_a_result_are_the_same_read_from_the_registry_or_from_the_enum() -> None:
    """``GraphRepository`` names the kinds with a result from the registry (a kind of another distribution is not in the enum)."""
    from openartifact.graph.node_types import node_type

    from_registry = {str(k) for k, t in NODE_TYPES.items() if t.produces_result}
    assert from_registry == {k.value for k in NodeKind if node_type(k).produces_result}
    assert from_registry  # not hollow


def _enum_message() -> str:
    names = [f"'{k.value}'" for k in NodeKind]
    return f"Input should be {', '.join(names[:-1])} or {names[-1]}"


def test_an_unknown_kind_fails_with_the_text_the_closed_enum_gave() -> None:
    from pydantic import ValidationError

    from openartifact.graph.schemas import NodeCreate

    with pytest.raises(ValidationError) as caught:
        NodeCreate(kind="nope")
    (error,) = caught.value.errors()
    assert (error["type"], error["loc"], error["msg"]) == ("enum", ("kind",), _enum_message())
    assert error["url"].endswith("/v/enum")
    with pytest.raises(ValidationError, match="Input should be 'trigger'"):
        NodeCreate(kind=5)  # type: ignore[arg-type]


def test_a_built_in_kind_stays_a_member_of_the_enum_in_the_schemas() -> None:
    from openartifact.graph.schemas import NodeCreate

    assert NodeCreate(kind="agent").kind is NodeKind.AGENT


def test_a_kind_a_distribution_registered_is_valid_and_listed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import copy

    from openartifact.graph.node_types import kind_of, node_type
    from openartifact.graph.schemas import NodeCreate

    extra = copy.copy(node_type(NodeKind.SET))
    extra.kind = "extra_set"
    monkeypatch.setitem(NODE_TYPES, "extra_set", extra)
    assert kind_of("extra_set") == "extra_set"
    assert NodeCreate(kind="extra_set").kind == "extra_set"
    listed = NodeCreate.model_json_schema()["$defs"]["NodeKind"]["enum"]
    assert listed == [*(k.value for k in NodeKind), "extra_set"]
    with_result = {str(k) for k, t in NODE_TYPES.items() if t.produces_result}
    assert ("extra_set" in with_result) is node_type(NodeKind.SET).produces_result is True
