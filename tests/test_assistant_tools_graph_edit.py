"""The draft tools of the assistant for graphs (card #260, ADR-125 addendum): an action built through the tools alone, the change log with the
author ``assistant``, refusals without a partial change, a secret in plain text, the write budget and the registry that has no publishing tool."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry, tools_graph_edit, tools_graphs
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.assistant.tool import WRITE_LIMIT
from openartifact.config import Settings
from tests.agent_support import HEADERS, SECURE, FakeLlm, completion, fake_llm, make_provider
from tests.assistant_support import unframed
from tests.helpers import graph_url, wait_until
from tests.test_assistant_session import finished, start, tool_call

URL = "/api/settings/assistant"
WRITES = ("create_graph", "add_node", "update_node", "delete_node", "connect", "disconnect")
READS = ("get_graph", "check_graph", "list_graphs")
SECRET_VALUE = "svc-secret-value-98765"
GITHUB_TOKEN = "ghp_" + "a1B2c3D4e5F6g7H8i9J0" * 2


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL,
            json={
                "provider_id": provider["id"],
                "model": "small",
                "enabled_tools": [*WRITES, *READS],
                "allow_writes": True,
            },
        )
        assert response.status_code == 200, response.text
        yield c


def use(
    api: TestClient, name: str, arguments: dict[str, Any] | None = None, session_id: str = ""
) -> tuple[bool, Any]:
    """Call a tool of the toolbox of a session: (error, the answer as JSON or the error text)."""

    async def work() -> tuple[bool, Any]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen, session_id=session_id).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments or {})
        )
        # the read tools of graphs (card #259) answer inside the frame for foreign text (card #269); the write tools do not
        return record.error, record.result if record.error else json.loads(
            unframed(record.result)[1]
        )

    assert api.portal is not None
    result: tuple[bool, Any] = api.portal.call(work)
    return result


def ok(api: TestClient, name: str, arguments: dict[str, Any]) -> Any:
    error, answer = use(api, name, arguments)
    assert not error, answer
    return answer


def refused(api: TestClient, name: str, arguments: dict[str, Any], message: str) -> str:
    error, answer = use(api, name, arguments)
    assert error, answer
    assert message in answer, answer
    return str(answer)


def log_of(api: TestClient, graph: dict[str, Any]) -> list[tuple[str, str, str]]:
    """The change log of a graph, oldest first: (kind, author kind, author name)."""
    base = "actions" if graph["kind"] == "action" else "pipelines"
    response = api.get(f"/api/{base}/{graph['id']}/changes")
    assert response.status_code == 200, response.text
    return [
        (e["kind"], e["actor_kind"], e["actor_name"]) for e in reversed(response.json()["items"])
    ]


def entries(api: TestClient, graph: dict[str, Any]) -> list[dict[str, Any]]:
    base = "actions" if graph["kind"] == "action" else "pipelines"
    return list(reversed(api.get(f"/api/{base}/{graph['id']}/changes").json()["items"]))


def published(api: TestClient, name: str) -> Any:
    """The published version of a graph by the read tool (``None``: never published, the draft runs)."""
    listed = ok(api, "list_graphs", {})["graphs"]
    return next(g for g in listed if g["name"] == name)["published_version"]


def draft(api: TestClient, graph: dict[str, Any]) -> dict[str, Any]:
    """The draft as the REST layer shows it (nodes and edges)."""
    detail = api.get(graph_url(graph)).json()
    return {"nodes": sorted(n["id"] for n in detail["nodes"]), "edges": detail["edges"]}


@pytest.fixture
def action(api: TestClient) -> dict[str, Any]:
    """An action 'Triage' made through the tools: its trigger and its output exist; nothing else yet."""
    made = ok(api, "create_graph", {"kind": "action", "name": "Triage"})
    return {"id": made["id"], "kind": "action", "name": "Triage", "nodes": made["nodes"]}


# ── the registry: no tool publishes ──────────────────────────────────


def test_the_write_tools_are_the_six_draft_tools_and_nothing_publishes() -> None:
    assert (
        registry.write_names()[: len(WRITES)] == WRITES
    )  # the draft tools of agents and guards (card #270) follow
    every = [t.name for t in (*tools_graphs.TOOLS, *tools_graph_edit.TOOLS)]
    assert len(every) == len(set(every))
    for name in every:
        for word in (
            "publish",
            "republish",
            "delete_graph",
            "discard",
            "restore",
            "rename",
            "observe",
            "guard",
        ):
            assert word not in name, name
    assert {t.name for t in tools_graph_edit.TOOLS} == set(WRITES)
    assert all(t.writes for t in registry.ASSISTANT_WRITE_TOOLS)
    assert not any(t.writes for t in registry.ASSISTANT_READ_TOOLS)
    assert set(WRITES) <= set(setting.write_tools()) and set(WRITES) <= set(setting.allowed_tools())
    for tool in tools_graph_edit.TOOLS:
        assert tool.description.startswith("Edits the draft; the user publishes."), tool.name


def test_the_write_tools_are_offered_only_with_allow_writes(api: TestClient) -> None:
    async def names(writes: bool) -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        frozen["allow_writes"] = writes
        return list(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

    assert api.portal is not None
    assert sorted(api.portal.call(names, True)) == sorted([*WRITES, *READS])
    assert sorted(api.portal.call(names, False)) == sorted(READS)
    api.put(URL, json={"allow_writes": False})
    refused(
        api, "create_graph", {"kind": "action", "name": "X"}, "there is no tool named create_graph"
    )
    assert api.get("/api/actions").json() == []


# ── building an action ───────────────────────────────────────────────


def test_an_action_is_built_through_the_tools_alone_and_the_log_names_the_assistant(
    api: TestClient, action: dict[str, Any]
) -> None:
    trigger = next(n for n in action["nodes"] if n["kind"] == "trigger")
    output = next(n for n in action["nodes"] if n["kind"] == "output")
    code = ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "code",
            "name": "Classify",
            "config": {"language": "python", "code": "print('{\"ok\": true}')"},
        },
    )["node"]
    assert code["kind"] == "code" and code["config"]["language"] == "python"
    assert code["inputs"] == ["in"] and code["outputs"] == ["pass", "fail"]
    cond = ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "if",
            "name": "Urgent?",
            "config": {
                "conditions": {
                    "type": "group",
                    "mode": "all",
                    "items": [
                        {
                            "type": "condition",
                            "value_type": "string",
                            "operator": "equals",
                            "left": "${var.priority}",
                            "right": "high",
                        }
                    ],
                }
            },
        },
    )["node"]
    assert cond["config"]["conditions"]["items"][0]["right"] == "high"
    assert cond["outputs"] == ["pass", "not_pass", "fail"]  # no yes, no, else
    # the trigger fed the output: the first connection of the trigger's output replaces that edge
    first = ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Trigger",
            "source_port": "out",
            "target": "Classify",
            "target_port": "in",
        },
    )
    assert first["replaced"]["target"] == output["name"]
    ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Classify",
            "source_port": "pass",
            "target": "Urgent?",
            "target_port": "in",
        },
    )
    ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Urgent?",
            "source_port": "pass",
            "target": output["id"],
            "target_port": "pass",
        },
    )
    ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Urgent?",
            "source_port": "not_pass",
            "target": output["id"],
            "target_port": "pass",
        },
    )
    edges = api.get(graph_url(action)).json()["edges"]
    assert len(edges) == 4 and trigger["id"] in {e["source_id"] for e in edges}

    checked = ok(api, "check_graph", {"graph": "Triage"})
    assert checked["errors"] == 0, checked["findings"]
    assert (
        api.get(f"{graph_url(action)}/check").json()["errors"] == 0
    )  # the REST check says the same
    # the draft only: nothing is published
    assert published(api, "Triage") is None

    assert log_of(api, action) == [
        ("created", "assistant", "Assistant"),
        ("node_added", "assistant", "Assistant"),
        ("node_added", "assistant", "Assistant"),
        ("edge_added", "assistant", "Assistant"),
        ("edge_added", "assistant", "Assistant"),
        ("edge_added", "assistant", "Assistant"),
        ("edge_added", "assistant", "Assistant"),
    ]
    added = [e["data"] for e in entries(api, action) if e["kind"] == "node_added"]
    assert added == [
        {"node": "Classify", "node_kind": "code"},
        {"node": "Urgent?", "node_kind": "if"},
    ]
    # names only, never a value
    assert "print(" not in json.dumps(entries(api, action))


def test_the_tools_describe_the_if_node_with_its_ports_and_the_format_of_its_tree() -> None:
    tools = {t.name: t for t in tools_graph_edit.TOOLS}
    for name in ("add_node", "update_node"):
        text = tools[name].description
        assert (
            '"type": "group"' in text
            and '"value_type": "string"|"number"|"boolean"|"datetime"|"array"|"object"' in text
        )
        assert "has key" in text and "length greater than" in text  # from the module
        assert "JSON text" in text and "not a quiet false" in text
        assert "pass and not_pass" in text and "on_failure" in text and "there is no else" in text
        assert "is before or equal" in text and ">=" in text  # the operators come from the module
        assert "${now}" in text
    assert "not_pass" in str(tools["connect"].parameters)


def test_an_if_node_is_changed_through_its_tree_and_a_bad_tree_is_refused_with_its_path(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(api, "add_node", {"graph": "Triage", "kind": "if", "name": "Gate"})
    tree: dict[str, Any] = {
        "type": "group",
        "mode": "any",
        "items": [
            {
                "type": "condition",
                "value_type": "number",
                "operator": ">",
                "left": "${var.n}",
                "right": "3",
            },
            {
                "type": "group",
                "mode": "all",
                "items": [
                    {
                        "type": "condition",
                        "value_type": "boolean",
                        "operator": "is true",
                        "left": "${var.ok}",
                        "right": "",
                    }
                ],
            },
        ],
    }
    changed = ok(
        api, "update_node", {"graph": "Triage", "node": "Gate", "config": {"conditions": tree}}
    )
    assert changed["changed"] == ["conditions"] and changed["node"]["config"]["conditions"] == tree
    bad = {**tree, "items": [{**tree["items"][0], "operator": "contains"}]}
    message = refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Gate", "config": {"conditions": bad}},
        "items[0]",
    )
    assert "does not belong to type 'number'" in message
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Gate", "config": {"left_1": "x"}},
        "has no setting 'left_1'",
    )
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Gate", "config": {"on_failure": "continue"}},
        "must be one of: fail, error_output",
    )
    again = ok(
        api,
        "update_node",
        {"graph": "Triage", "node": "Gate", "config": {"on_failure": "error_output"}},
    )
    assert again["node"]["config"]["on_failure"] == "error_output"


def test_the_tools_describe_the_rules_of_the_switch_node() -> None:
    tools = {t.name: t for t in tools_graph_edit.TOOLS}
    for name in ("add_node", "update_node"):
        text = tools[name].description
        assert "A Switch node takes `rules`" in text and "at most 20 rules" in text
        assert "keeps its `id`" in text and "`case_N`" in text
        assert '"none" (the default' in text and "`fallback_rule`" in text
    assert "case_1 .. case_20, else" in str(tools["connect"].parameters)


def _rule(name: str, right: str) -> dict[str, Any]:
    condition = {
        "type": "condition",
        "value_type": "string",
        "operator": "equals",
        "left": "${var.tier}",
        "right": right,
    }
    return {"name": name, "conditions": {"type": "group", "mode": "all", "items": [condition]}}


def test_a_switch_is_built_through_its_rules_and_a_connection_follows_a_rule_that_keeps_its_id(
    api: TestClient, action: dict[str, Any]
) -> None:
    added = ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "switch",
            "name": "Route",
            "config": {"rules": [_rule("Gold", "gold"), _rule("Silver", "silver")]},
        },
    )
    rules = added["node"]["config"]["rules"]
    assert [r["id"] for r in rules] == ["r1", "r2"]  # the server gives the ids
    ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Route",
            "source_port": "case_2",
            "target": "Output",
            "target_port": "pass",
        },
    )
    swapped = [rules[1], rules[0]]  # the rules as get_graph gave them, in the new order
    ok(api, "update_node", {"graph": "Triage", "node": "Route", "config": {"rules": swapped}})
    edges = api.get(graph_url(action)).json()["edges"]
    assert [(e["source_port"], e["target_port"]) for e in edges if e["source_port"] != "out"] == [
        ("case_1", "pass")
    ]
    refused(
        api,
        "update_node",
        {
            "graph": "Triage",
            "node": "Route",
            "config": {"rules": [_rule("Gold", "gold"), {"name": "Bad"}]},
        },
        "Rule 2",
    )
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Route", "config": {"case_1": "gold"}},
        "has no setting 'case_1'",
    )


def test_an_if_is_added_inside_a_stage_by_its_name_and_placed_in_its_frame(api: TestClient) -> None:
    ok(api, "create_graph", {"kind": "pipeline", "name": "Routed"})
    ok(api, "add_node", {"graph": "Routed", "kind": "stage", "name": "Triage stage"})
    action = ok(
        api,
        "add_node",
        {"graph": "Routed", "kind": "action", "name": "Classify", "stage": "Triage stage"},
    )
    branch = ok(
        api,
        "add_node",
        {"graph": "Routed", "kind": "if", "name": "Urgent?", "stage": "Triage stage"},
    )
    assert branch["node"]["stage"] == "Triage stage"
    graph = api.get(graph_url({"kind": "pipeline", "id": _id_of(api, "Routed")})).json()
    placed = {n["name"]: n for n in graph["nodes"]}
    assert (
        placed["Urgent?"]["x"] == placed["Classify"]["x"]
    )  # inside the stage, under the action, not in a column of the canvas
    assert placed["Urgent?"]["y"] > placed["Classify"]["y"]
    assert action["node"]["stage"] == "Triage stage"
    loose = ok(api, "add_node", {"graph": "Routed", "kind": "if", "name": "Loose"})
    assert loose["node"]["stage"] is None, "without a stage it sits on the line between the stages"


def _id_of(api: TestClient, name: str) -> str:
    return str(next(g for g in ok(api, "list_graphs", {})["graphs"] if g["name"] == name)["id"])


def test_update_merges_the_config_per_key_logs_the_fields_and_a_no_op_writes_nothing(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(
        api,
        "add_node",
        {
            "graph": "Triage",
            "kind": "code",
            "name": "Run",
            "config": {"language": "python", "code": "x = 1"},
        },
    )
    changed = ok(
        api, "update_node", {"graph": "Triage", "node": "Run", "config": {"code": "x = 2"}}
    )
    assert changed["changed"] == ["code"]
    assert changed["node"]["config"] == {"language": "python", "code": "x = 2"}  # language stayed
    renamed = ok(api, "update_node", {"graph": "Triage", "node": "Run", "name": "Execute"})
    assert renamed["changed"] == ["name"] and renamed["node"]["name"] == "Execute"
    ok(api, "update_node", {"graph": "Triage", "node": "Execute", "config": {"code": None}})
    assert (
        ok(api, "get_graph", {"graph": "Triage"})["nodes"][2]["config"]["code"] == ""
    )  # back to the default
    before = len(log_of(api, action))
    again = ok(
        api, "update_node", {"graph": "Triage", "node": "Execute", "config": {"language": "python"}}
    )
    assert again["changed"] == []
    moved = ok(api, "update_node", {"graph": "Triage", "node": "Execute", "x": 700, "y": 300})
    assert moved["changed"] == []  # a move changes no definition
    assert len(log_of(api, action)) == before
    last = entries(api, action)[-1]
    assert (last["kind"], last["data"]["fields"]) == ("node_changed", ["code"])
    name_entry = next(e for e in entries(api, action) if e["data"].get("was") == "Run")
    assert name_entry["data"] == {
        "node": "Execute",
        "node_kind": "code",
        "fields": ["name"],
        "was": "Run",
    }


def test_delete_and_disconnect_are_logged_and_the_fixed_nodes_stay(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(api, "add_node", {"graph": "Triage", "kind": "code", "name": "Run"})
    edge = ok(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Trigger",
            "source_port": "out",
            "target": "Run",
            "target_port": "in",
        },
    )["edge"]
    removed = ok(api, "disconnect", {"graph": "Triage", "edge": edge["id"]})
    assert removed["removed"]["target"] == "Run"
    deleted = ok(api, "delete_node", {"graph": "Triage", "node": "Run"})
    assert deleted["deleted"]["name"] == "Run" and deleted["deleted"]["kind"] == "code"
    refused(
        api, "delete_node", {"graph": "Triage", "node": "Trigger"}, "The trigger of a action stays"
    )
    kinds = [k for k, _, _ in log_of(api, action)]
    assert kinds == ["created", "node_added", "edge_added", "edge_removed", "node_removed"]
    refused(api, "disconnect", {"graph": "Triage", "edge": edge["id"]}, "No edge")


def test_connecting_what_is_connected_already_changes_and_logs_nothing(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(api, "add_node", {"graph": "Triage", "kind": "code", "name": "Run"})
    args = {
        "graph": "Triage",
        "source": "Trigger",
        "source_port": "out",
        "target": "Run",
        "target_port": "in",
    }
    ok(api, "connect", args)
    before = log_of(api, action)
    assert ok(api, "connect", args)["unchanged"] is True
    assert log_of(api, action) == before


# ── refusals: a tool error and no partial change ─────────────────────


def test_a_refused_call_is_a_tool_error_and_changes_nothing(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(
        api,
        "add_node",
        {"graph": "Triage", "kind": "code", "name": "Run", "config": {"language": "python"}},
    )
    before = (draft(api, action), log_of(api, action), ok(api, "get_graph", {"graph": "Triage"}))

    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Run", "name": "Renamed", "config": {"language": "ruby"}},
        "'language' must be one of: sh, python",
    )
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Run", "config": {"colour": "red"}},
        "A code has no setting 'colour'",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "code", "name": "Second", "config": {"code": 5}},
        "'code' must be text",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "code", "name": "run"},
        "names are unique in a graph",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "teleporter", "name": "T"},
        "Unknown node kind 'teleporter'",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "trigger", "name": "Another"},
        "comes with its trigger",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "action", "name": "A"},
        "An action needs a stage",
    )
    refused(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Trigger",
            "source_port": "nowhere",
            "target": "Run",
            "target_port": "in",
        },
        "nowhere",
    )
    refused(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Run",
            "source_port": "pass",
            "target": "Run",
            "target_port": "in",
        },
        "cannot feed itself",
    )
    refused(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Run",
            "source_port": "fail",
            "target": "Output",
            "target_port": "pass",
        },
        "fail",
    )
    refused(
        api,
        "connect",
        {
            "graph": "Triage",
            "source": "Ghost",
            "source_port": "out",
            "target": "Run",
            "target_port": "in",
        },
        "No source node 'Ghost'",
    )
    refused(api, "update_node", {"graph": "Triage", "node": "Run"}, "Nothing to change")
    refused(api, "create_graph", {"kind": "action", "name": "triage"}, "names are unique per kind")
    refused(api, "create_graph", {"kind": "guard", "name": "G"}, "kind must be pipeline or action")

    assert (
        draft(api, action),
        log_of(api, action),
        ok(api, "get_graph", {"graph": "Triage"}),
    ) == before


# ── secrets ──────────────────────────────────────────────────────────


def test_a_secret_in_plain_text_is_refused_with_the_way_out_and_a_reference_is_accepted(
    api: TestClient, action: dict[str, Any]
) -> None:
    assert api.put("/api/secrets/SVC_KEY", json={"value": SECRET_VALUE}).status_code in (200, 201)
    http = {
        "graph": "Triage",
        "kind": "http",
        "name": "Fetch",
        "config": {"url": "https://example.org/data"},
    }
    ok(api, "add_node", http)
    before = log_of(api, action)

    for headers, kind in (
        (f"Authorization: Bearer {GITHUB_TOKEN}", "a GitHub token"),
        ("X-Auth: Authorization: Bearer abcdefgh12345678abcdefgh", "Bearer"),
        (f"X-Key: {SECRET_VALUE}", "'SVC_KEY'"),
    ):
        text = refused(
            api,
            "update_node",
            {"graph": "Triage", "node": "Fetch", "config": {"headers": headers}},
            "${secret:",
        )
        assert "'headers'" in text and GITHUB_TOKEN not in text and SECRET_VALUE not in text, text
        if kind.startswith("a "):
            assert kind in text
    refused(
        api,
        "add_node",
        {
            **http,
            "name": "Fetch 2",
            "config": {"url": "https://x.org", "headers": f"Authorization: Bearer {GITHUB_TOKEN}"},
        },
        "${secret:NAME}",
    )
    assert log_of(api, action) == before
    assert ok(api, "get_graph", {"graph": "Triage"})["nodes"][2]["config"]["headers"] == ""

    accepted = ok(
        api,
        "update_node",
        {
            "graph": "Triage",
            "node": "Fetch",
            "config": {"headers": "Authorization: Bearer ${secret:SVC_KEY}"},
        },
    )
    assert accepted["node"]["config"]["headers"] == "Authorization: Bearer ${secret:SVC_KEY}"
    assert log_of(api, action)[-1] == ("node_changed", "assistant", "Assistant")


def test_credential_settings_and_secret_names_are_not_set_by_the_assistant(
    api: TestClient, action: dict[str, Any]
) -> None:
    ok(api, "add_node", {"graph": "Triage", "kind": "code", "name": "Run"})
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Run", "config": {"secrets": "API_KEY"}},
        "'secrets' is a credential setting",
    )
    refused(
        api,
        "add_node",
        {"graph": "Triage", "kind": "github", "name": "Repo", "config": {"secret": "my-token"}},
        "is a credential setting",
    )
    # a script may name a variable password: the shapes and the stored values are checked in code, the loose assignment is not
    ok(
        api,
        "update_node",
        {"graph": "Triage", "node": "Run", "config": {"code": "password = lookup_password(user)"}},
    )
    refused(
        api,
        "update_node",
        {"graph": "Triage", "node": "Run", "config": {"code": f"t = '{GITHUB_TOKEN}'"}},
        "a GitHub token",
    )


# ── the budget ───────────────────────────────────────────────────────


def test_a_session_may_make_thirty_write_calls_and_the_error_says_so(
    api: TestClient, action: dict[str, Any]
) -> None:
    assert WRITE_LIMIT == 30
    ok(api, "add_node", {"graph": "Triage", "kind": "code", "name": "Run"})  # its own budget
    for n in range(WRITE_LIMIT):
        error, answer = use(
            api, "update_node", {"graph": "Triage", "node": "Run", "x": n}, "session-1"
        )
        assert not error, (n, answer)
    text = refused_in(api, "session-1")
    assert "at most 30 write calls" in text
    # a read tool is no write call, another session has a budget of its own
    assert not use(api, "get_graph", {"graph": "Triage"}, "session-1")[0]
    assert not use(api, "update_node", {"graph": "Triage", "node": "Run", "x": 1}, "session-2")[0]


def refused_in(api: TestClient, session_id: str) -> str:
    error, answer = use(api, "update_node", {"graph": "Triage", "node": "Run", "x": 99}, session_id)
    assert error, answer
    return str(answer)


def test_a_refused_call_counts_against_the_budget(api: TestClient, action: dict[str, Any]) -> None:
    for _ in range(WRITE_LIMIT):
        assert use(api, "delete_node", {"graph": "Triage", "node": "Ghost"}, "loop")[0]
    assert "at most 30 write calls" in str(
        use(api, "delete_node", {"graph": "Triage", "node": "Ghost"}, "loop")[1]
    )


# ── a session with the model ─────────────────────────────────────────


def test_a_session_builds_in_the_draft_and_offers_no_publishing_tool(
    api: TestClient, llm: FakeLlm
) -> None:
    llm.script = [
        (200, tool_call("create_graph", {"kind": "pipeline", "name": "Weekly"}, "c1")),
        (200, tool_call("add_node", {"graph": "Weekly", "kind": "stage", "name": "Prepare"}, "c2")),
        (200, completion("Done; you can publish it.")),
    ]
    done = finished(api, start(api, "Make a pipeline"))
    assert done.status == "done"
    offered = {t["function"]["name"] for t in llm.completions()[0]["json"]["tools"]}
    assert offered == {*WRITES, *READS}
    assert not [n for n in offered if "publish" in n]
    assert [c["ok"] for m in done.messages or [] for c in m.tool_calls] == [True, True]
    pipeline = next(g for g in api.get("/api/pipelines").json() if g["name"] == "Weekly")
    wait_until(
        lambda: log_of(api, {"id": pipeline["id"], "kind": "pipeline"}),
        lambda log: len(log) == 2,
        5,
    )
    assert log_of(api, {"id": pipeline["id"], "kind": "pipeline"}) == [
        ("created", "assistant", "Assistant"),
        ("node_added", "assistant", "Assistant"),
    ]
    assert published(api, "Weekly") is None
