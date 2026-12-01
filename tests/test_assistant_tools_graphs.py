"""The read tools of the assistant for graphs, node types, the check and versions (card #259, ADR-125 addendum): each tool over a graph with
several kinds of nodes, a secret that stays a reference, the manifest kinds, the allow-list and no credential tool."""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact import database
from openartifact.agents.board_tool_names import BOARD_TOOLS
from openartifact.app import _create_app
from openartifact.assistant import config as setting
from openartifact.assistant import registry
from openartifact.assistant import session as run
from openartifact.assistant.freeze import freeze_assistant
from openartifact.config import Settings
from openartifact.graph.node_types import NODE_TYPES
from tests.agent_support import HEADERS, SECURE, FakeLlm, fake_llm, make_provider
from tests.helpers import connect, graph_url, kind_of, node, post

URL = "/api/settings/assistant"
NEW = (
    "list_graphs",
    "get_graph",
    "list_node_types",
    "get_node_type",
    "check_graph",
    "list_graph_versions",
    "get_graph_version",
)
SECRET_VALUE = "svc-secret-value-98765"
#: The draft tools of card #260 (they are registered as write tools; their own tests are in test_assistant_tools_graph_edit.py).
WRITE_NEW = ("create_graph", "add_node", "update_node", "delete_node", "connect", "disconnect")


@pytest.fixture
def llm() -> Generator[FakeLlm, None, None]:
    with fake_llm() as server:
        yield server


@pytest.fixture
def api(migrated_settings: Settings, llm: FakeLlm) -> Generator[TestClient, None, None]:
    with TestClient(_create_app(migrated_settings.model_copy(update=SECURE)), headers=HEADERS) as c:
        provider = make_provider(c, llm)
        response = c.put(
            URL, json={"provider_id": provider["id"], "model": "small", "enabled_tools": list(NEW)}
        )
        assert response.status_code == 200, response.text
        yield c


def use(api: TestClient, name: str, arguments: dict[str, Any] | None = None) -> tuple[bool, Any]:
    """Call a tool of the toolbox of a session and return (error, the answer as JSON or the error text)."""

    async def work() -> tuple[bool, Any]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        record = await run.build_toolbox(api.app, frozen).call(  # type: ignore[arg-type]
            "c1", name, json.dumps(arguments or {})
        )
        return record.error, record.result if record.error else json.loads(record.result)

    assert api.portal is not None
    result: tuple[bool, Any] = api.portal.call(work)
    return result


@pytest.fixture
def built(api: TestClient) -> dict[str, Any]:
    """An action 'Fetcher' (an HTTP node with a secret in its header and a node that reads nothing) and a pipeline that runs it."""
    assert api.put("/api/secrets/SVC_KEY", json={"value": SECRET_VALUE}).status_code in (200, 201)
    action = post(api, "/api/actions", name="Fetcher")
    trigger, out = kind_of(api, action, "trigger"), kind_of(api, action, "output")
    for edge in api.get(graph_url(action)).json()["edges"]:
        api.delete(f"{graph_url(action)}/edges/{edge['id']}")
    fetch = node(
        api,
        action,
        "http",
        name="Fetch page",
        config={
            "url": "https://example.org/data",
            "headers": "Authorization: Bearer ${secret:SVC_KEY}",
        },
    )
    connect(api, action, trigger, "out", fetch, "in")
    connect(api, action, fetch, "pass", out, "pass")
    pipeline = post(api, "/api/pipelines", name="Intake")
    stage = node(api, pipeline, "stage", name="Prepare")
    step = node(api, pipeline, "action", stage_id=stage["id"], name="Do fetch", x=24, y=48)
    connect(api, pipeline, kind_of(api, pipeline, "trigger"), "out", stage, "start")
    connect(api, pipeline, stage, "start", step, "in")
    connect(api, pipeline, step, "pass", stage, "end")
    api.patch(f"{graph_url(pipeline)}/nodes/{step['id']}", json={"definition_id": action["id"]})
    return {"action": action, "pipeline": pipeline, "fetch": fetch, "stage": stage, "step": step}


def publish(api: TestClient, graph: dict[str, Any]) -> None:
    assert api.post(f"{graph_url(graph)}/publish").status_code == 200


# ── the allow-list ───────────────────────────────────────────────────


def test_the_new_names_are_on_the_allow_list_and_the_registry_is_the_one_place() -> None:
    allowed = setting.allowed_tools()
    assert set(NEW) <= set(allowed)
    assert registry.read_names() == NEW and registry.write_names() == (
        *WRITE_NEW,
        "set_agent_draft",
        "set_guard_draft",
    )
    assert not set(NEW) & set(BOARD_TOOLS)  # no name is shared with a board tool
    assert len(allowed) == len(set(allowed))
    assert [t for t in allowed if "secret" in t or "credential" in t] == []
    assert set(NEW).isdisjoint(setting.write_tools())


def test_a_tool_not_named_in_the_definition_is_not_offered(api: TestClient) -> None:
    api.put(URL, json={"enabled_tools": ["list_graphs", "list_pipelines"]})

    async def names() -> list[str]:
        async with database.new_session() as db:
            frozen = await freeze_assistant(db)
        return list(run.build_toolbox(api.app, frozen)._tools)  # type: ignore[arg-type]

    assert api.portal is not None
    assert api.portal.call(names) == ["list_pipelines", "list_graphs"]
    error, text = use(api, "get_graph", {"graph": "x"})
    assert error and text == "Error: there is no tool named get_graph"


def test_the_setting_refuses_a_tool_that_is_not_listed(api: TestClient) -> None:
    refused = api.put(URL, json={"enabled_tools": ["list_graphs", "get_secret"]})
    assert refused.status_code == 422
    assert "'get_secret' is not a tool of the assistant" in refused.text


def test_the_options_list_the_new_tools_as_read_with_their_first_sentence(api: TestClient) -> None:
    tools = {t["name"]: t for t in api.get(f"{URL}/options").json()["tools"]}
    for name in NEW:
        assert tools[name]["kind"] == "read"
        assert tools[name]["description"].endswith(".") and "\n" not in tools[name]["description"]
    assert tools["list_graphs"]["description"].startswith("The pipelines and action definitions")


# ── graphs ───────────────────────────────────────────────────────────


def test_list_graphs_gives_both_kinds_published_version_and_draft_changes(
    api: TestClient, built: dict[str, Any]
) -> None:
    publish(api, built["action"])
    _, both = use(api, "list_graphs")
    by_name = {g["name"]: g for g in both["graphs"]}
    assert by_name["Fetcher"]["kind"] == "action" and by_name["Intake"]["kind"] == "pipeline"
    assert by_name["Fetcher"]["published_version"] == 1
    assert by_name["Fetcher"]["has_draft_changes"] is False
    assert by_name["Intake"]["published_version"] is None
    assert by_name["Fetcher"]["node_count"] == 3
    node(api, built["action"], "timer", name="Wait", seconds=5)
    _, only = use(api, "list_graphs", {"kind": "action"})
    assert [g["name"] for g in only["graphs"]] == ["Fetcher"]
    assert only["graphs"][0]["has_draft_changes"] is True
    error, text = use(api, "list_graphs", {"kind": "board"})
    assert error and "kind must be one of: pipeline, action" in text


def test_get_graph_shows_nodes_ports_stage_and_the_secret_as_a_reference(
    api: TestClient, built: dict[str, Any]
) -> None:
    error, data = use(api, "get_graph", {"graph": "Fetcher"})
    assert not error and data["version"] == "draft"
    fetch = next(n for n in data["nodes"] if n["name"] == "Fetch page")
    assert fetch["kind"] == "http"
    assert fetch["config"]["headers"] == "Authorization: Bearer ${secret:SVC_KEY}"
    assert fetch["config"]["url"] == "https://example.org/data"
    assert fetch["inputs"] == ["in"] and "pass" in fetch["outputs"]
    assert SECRET_VALUE not in json.dumps(data)
    assert {e["source"] for e in data["edges"]} >= {"Fetch page"}
    assert any(
        e["source"] == "Fetch page" and e["source_port"] == "pass" and e["target_port"] == "pass"
        for e in data["edges"]
    )
    # the same by id and by URL name, in the other kind it is a pipeline with a stage and a linked action
    assert use(api, "get_graph", {"graph": built["action"]["id"]})[1]["nodes"] == data["nodes"]
    _, pipeline = use(api, "get_graph", {"graph": "intake"})
    step = next(n for n in pipeline["nodes"] if n["name"] == "Do fetch")
    assert step["stage"] == "Prepare" and step["linked_graph"] == "Fetcher"
    assert step["linked_graph_id"] == built["action"]["id"]


def test_get_graph_reads_a_version_and_published_follows_what_runs(
    api: TestClient, built: dict[str, Any]
) -> None:
    action = built["action"]
    _, nothing = use(api, "get_graph", {"graph": "Fetcher", "version": "published"})
    assert nothing["version"] == "draft"  # nothing is published: the draft runs
    publish(api, action)
    node(api, action, "timer", name="Wait", seconds=5)
    _, draft = use(api, "get_graph", {"graph": "Fetcher"})
    _, published = use(api, "get_graph", {"graph": "Fetcher", "version": "published"})
    _, first = use(api, "get_graph", {"graph": "Fetcher", "version": "1"})
    assert "Wait" in [n["name"] for n in draft["nodes"]]
    assert published["version"] == "1" and "Wait" not in [n["name"] for n in published["nodes"]]
    assert first["nodes"] == published["nodes"]
    assert draft["graph"]["has_draft_changes"] is True
    error, text = use(api, "get_graph", {"graph": "Fetcher", "version": "7"})
    assert error and text == "Error: not_found: Version 7 of 'Fetcher'"
    error, text = use(api, "get_graph", {"graph": "Fetcher", "version": "newest"})
    assert error and "version must be 'draft', 'published' or the number" in text


def test_an_unknown_graph_is_not_found_in_every_tool(api: TestClient) -> None:
    for name, extra in [
        ("get_graph", {}),
        ("check_graph", {}),
        ("list_graph_versions", {}),
        ("get_graph_version", {"number": 1}),
    ]:
        error, text = use(api, name, {"graph": "Nope", **extra})
        assert (
            error
            and text == "Error: not_found: No pipeline or action 'Nope'. Find one with list_graphs"
        )
    error, text = use(api, "get_graph", {})
    assert error and text == "Error: graph is needed (a text)"


def test_a_name_shared_by_a_pipeline_and_an_action_needs_the_kind(api: TestClient) -> None:
    pipeline = post(api, "/api/pipelines", name="Same")
    action = post(api, "/api/actions", name="Same")
    error, text = use(api, "get_graph", {"graph": "Same"})
    assert error and "is both a pipeline and an action: say kind" in text
    assert pipeline["id"] in text and action["id"] in text
    assert (
        use(api, "get_graph", {"graph": "Same", "kind": "action"})[1]["graph"]["kind"] == "action"
    )
    assert use(api, "get_graph", {"graph": pipeline["id"]})[1]["graph"]["kind"] == "pipeline"


# ── versions ─────────────────────────────────────────────────────────


def test_versions_are_listed_newest_first_and_one_is_read(
    api: TestClient, built: dict[str, Any]
) -> None:
    action = built["action"]
    assert use(api, "list_graph_versions", {"graph": "Fetcher"})[1]["versions"] == []
    publish(api, action)
    node(api, action, "timer", name="Wait", seconds=5)
    publish(api, action)
    _, listed = use(api, "list_graph_versions", {"graph": "Fetcher"})
    assert [(v["number"], v["current"]) for v in listed["versions"]] == [(2, True), (1, False)]
    assert [v["node_count"] for v in listed["versions"]] == [4, 3]
    _, one = use(api, "get_graph_version", {"graph": "Fetcher", "number": 1})
    assert one["number"] == 1 and one["current"] is False
    assert "Wait" not in [n["name"] for n in one["nodes"]]
    fetch = next(n for n in one["nodes"] if n["name"] == "Fetch page")
    assert fetch["config"]["headers"] == "Authorization: Bearer ${secret:SVC_KEY}"
    error, text = use(api, "get_graph_version", {"graph": "Fetcher", "number": 9})
    assert error and text == "Error: not_found: Version 9 of 'Fetcher'"
    error, text = use(api, "get_graph_version", {"graph": "Fetcher", "number": "one"})
    assert error and text == "Error: number must be a whole number from 1"


# ── check ────────────────────────────────────────────────────────────


def test_check_graph_is_the_result_of_the_check_route(
    api: TestClient, built: dict[str, Any]
) -> None:
    action = built["action"]
    node(
        api,
        action,
        "http",
        name="Broken call",
        config={"url": "https://example.org/x", "headers": "X-Key: ${secret:NOT_THERE}"},
    )
    _, found = use(api, "check_graph", {"graph": "Fetcher"})
    route = api.get(f"{graph_url(action)}/check").json()
    assert found["findings"] == route["findings"]  # the same findings, in the same order
    assert (found["errors"], found["warnings"]) == (route["errors"], route["warnings"])
    (missing,) = [f for f in found["findings"] if f["code"] == "secret_missing"]
    assert missing["level"] == "error" and missing["node_name"] == "Broken call"
    assert missing["message"] == "the secret 'NOT_THERE' does not exist"
    assert SECRET_VALUE not in json.dumps(found)  # SVC_KEY exists: no finding, and no value


# ── node types ───────────────────────────────────────────────────────


def test_list_node_types_holds_every_kind_of_the_manifests(api: TestClient) -> None:
    _, data = use(api, "list_node_types")
    kinds = {t["kind"]: t for t in data["node_types"]}
    assert set(kinds) == {t.kind.value for t in NODE_TYPES.values()}
    assert kinds["agent"]["label"] == "Agent" and kinds["agent"]["menu_group"] == "AI"
    assert kinds["agent"]["addable"] is True and kinds["trigger"]["addable"] is False
    assert kinds["trigger"]["addable"] is False and kinds["agent"]["scopes"] == ["action"]
    assert all(t["purpose"] and "\n" not in t["purpose"] for t in kinds.values())


def test_get_node_type_is_the_description_of_the_manifest(api: TestClient) -> None:
    _, data = use(api, "get_node_type", {"kind": "http"})
    manifest = next(t for t in NODE_TYPES.values() if t.kind.value == "http").describe()
    assert data["settings"] == manifest["settings"]
    assert [p["name"] for p in data["inputs"]] == [p["name"] for p in manifest["inputs"]]
    assert [p["name"] for p in data["outputs"]] == [p["name"] for p in manifest["outputs"]]
    timeout = next(s for s in data["settings"] if s["key"] == "timeout_seconds")
    assert timeout["type"] in ("integer", "number")
    assert timeout["minimum"] is not None and timeout["maximum"] is not None
    assert timeout["default"] is not None
    error, text = use(api, "get_node_type", {"kind": "teleport"})
    assert (
        error and text == "Error: not_found: No node kind 'teleport'. Find one with list_node_types"
    )
