"""The inputs of a guard action, mapped where the guard is attached: stored and served (ADR-177, package P2, card #637).

An attachment keeps ``input_values`` (``{input name: text}``, the shape of an action node's mapping); ``POST /guard-attachments`` takes it,
``PUT /guard-attachments/{id}/inputs`` replaces it. The guard says which action its places map (``runs_action_id``: the published version's).
Each refusal is a 422 with one sentence; a node written by its name is stored by its id; the change log names the inputs, never the texts;
a run freezes the mapping it starts with. The engine does not bind the values yet (P3).
"""

from __future__ import annotations

import json
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.snapshot import freeze_guards
from openartifact.graph.field_schema import MAX_EXTRA_CHARS
from openartifact.schemas_common import BODY_MAX_LENGTH
from tests.helpers import build_pipeline, db_session_context, graph_url, kind_of, node, post
from tests.test_history import HEADERS, TOKEN

GUARDS = "/api/guards"
ATTACHMENTS = "/api/guard-attachments"
INPUTS = [
    {"name": "history", "type": "text", "required": True},
    {"name": "rounds", "type": "number", "required": False, "default": "5"},
]
SECRET_TEXT = "the-private-record-of-the-last-rounds"


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _guard_action(
    client: TestClient, name: str = "Logic Health Guard", inputs: list[dict[str, Any]] | None = None
) -> dict[str, Any]:
    """A guard action whose Trigger declares ``inputs`` (by default ``history`` required and ``rounds`` with a default)."""
    action = post(client, "/api/actions", name=name, purpose="guard")
    trigger = kind_of(client, action, "trigger")
    response = client.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={"config": {"inputs": INPUTS if inputs is None else inputs}},
    )
    assert response.status_code == 200, response.text
    return action


def _guard(client: TestClient, action: dict[str, Any] | None, **extra: Any) -> dict[str, Any]:
    """A guard on every scope, published as version 1: runs ``action`` when given, else only pauses."""
    fields: dict[str, Any] = {
        "name": "Logic health",
        "trigger": {"type": "event", "events": ["enter"]},
        "when": {"type": "group", "mode": "all", "items": []},
        "consequence": "pause",
        **extra,
    }
    if action is not None:
        fields |= {"consequence": "run_action", "action_id": action["id"]}
    guard = post(client, GUARDS, **fields)
    published = client.post(f"{GUARDS}/{guard['id']}/publish")
    assert published.status_code == 200, published.text
    return published.json()["guard"]  # type: ignore[no-any-return]


def _watched_action(client: TestClient) -> tuple[dict[str, Any], dict[str, Any]]:
    """An action definition with one Code node called Summarise: the holder of a ``definition`` or ``node`` scope."""
    action = post(client, "/api/actions", name="Analyze")
    code = node(client, action, "code", name="Summarise", config={"language": "sh", "code": "echo"})
    return action, code


def _attach(
    client: TestClient,
    guard: dict[str, Any],
    holder: dict[str, Any],
    scope_type: str,
    scope_id: str | None,
    **body: Any,
) -> Any:
    return client.post(
        ATTACHMENTS,
        json={
            "guard_id": guard["id"],
            "graph_id": holder["id"],
            "scope_type": scope_type,
            "scope_id": scope_id,
            **body,
        },
    )


def _refused(response: Any, sentence: str) -> None:
    assert response.status_code == 422, response.text
    assert sentence in response.json()["detail"], response.text


def test_a_place_maps_the_inputs_when_attached_and_a_put_replaces_them_with_nodes_stored_by_id(
    client: TestClient,
) -> None:
    holder, summarise = _watched_action(client)
    guard = _guard(client, _guard_action(client))
    attached = _attach(
        client,
        guard,
        holder,
        "node",
        summarise["id"],
        input_values={"history": "${node:Summarise.output}", "rounds": ""},
    )
    assert attached.status_code == 201, attached.text
    place = attached.json()
    # only the filled rows; the node by the name its card shows is stored by its id
    assert place["input_values"] == {"history": f"${{node:{summarise['id']}.output}}"}
    assert (
        client.get(f"{ATTACHMENTS}/{place['id']}").json()["input_values"] == place["input_values"]
    )
    listed = client.get(f"{GUARDS}/{guard['id']}").json()["attachments"]
    assert [a["input_values"] for a in listed] == [place["input_values"]]

    # the whole mapping is replaced: history goes, rounds comes; a node that does not exist is stored as written (the check reports it)
    replaced = client.put(
        f"{ATTACHMENTS}/{place['id']}/inputs",
        json={"input_values": {"rounds": "${input.max_rounds} and ${node:Nobody.output}"}},
    )
    assert replaced.status_code == 200, replaced.text
    assert replaced.json()["input_values"] == {
        "rounds": "${input.max_rounds} and ${node:Nobody.output}"
    }
    # the integration API has the same route; {} clears the mapping
    cleared = client.put(
        f"/api/v1/guard-attachments/{place['id']}/inputs", json={"input_values": {}}
    )
    assert cleared.status_code == 200, cleared.text
    assert client.get(f"{ATTACHMENTS}/{place['id']}").json()["input_values"] == {}
    assert client.put(f"{ATTACHMENTS}/nope/inputs", json={"input_values": {}}).status_code == 404


def test_a_text_of_the_full_content_length_is_kept_whole_and_one_character_more_is_refused(
    client: TestClient,
) -> None:
    assert MAX_EXTRA_CHARS == BODY_MAX_LENGTH == 100_000
    holder, _summarise = _watched_action(client)
    place = _attach(
        client, _guard(client, _guard_action(client)), holder, "definition", None
    ).json()
    url = f"{ATTACHMENTS}/{place['id']}/inputs"
    whole = client.put(url, json={"input_values": {"history": "x" * 100_000}})
    assert whole.status_code == 200, whole.text
    assert len(whole.json()["input_values"]["history"]) == 100_000
    _refused(
        client.put(url, json={"input_values": {"history": "x" * 100_001}}),
        "'input_values': the value of 'history' is a text of at most 100000 characters",
    )
    _refused(
        client.put(url, json={"input_values": {"Not a name": "x"}}),
        "'input_values': The name 'Not a name' is not valid: letters (a to z, either case), digits and _, starting with a letter or _, at most 32 characters",
    )
    too_many = {f"i{n}": "x" for n in range(31)}
    _refused(
        client.put(url, json={"input_values": too_many}), "'input_values' maps at most 30 inputs"
    )
    assert client.get(f"{ATTACHMENTS}/{place['id']}").json()["input_values"] == {
        "history": "x" * 100_000
    }, "a refusal changes nothing"


def test_what_a_place_cannot_map_is_refused_with_one_sentence(client: TestClient) -> None:
    holder, summarise = _watched_action(client)
    judge = _guard_action(client, "Judge")
    guard = _guard(client, judge)
    # a guard that runs no action, and one whose action declares no inputs
    pausing = _guard(client, None, name="Pause only")
    _refused(
        _attach(client, pausing, holder, "definition", None, input_values={"history": "x"}),
        "The guard 'Pause only' runs no action that takes inputs",
    )
    bare = _guard(client, _guard_action(client, "Bare", inputs=[]), name="Bare guard")
    _refused(
        _attach(client, bare, holder, "definition", None, input_values={"history": "x"}),
        "The guard 'Bare guard' runs no action that takes inputs",
    )
    # an empty mapping is no mapping: those guards can still be attached, and a mapping cleared
    assert _attach(client, pausing, holder, "definition", None, input_values={}).status_code == 201
    # a name the action does not declare
    _refused(
        _attach(client, guard, holder, "definition", None, input_values={"nope": "x"}),
        "The action 'Judge' declares no input 'nope' (its inputs: history, rounds)",
    )
    # a secret
    _refused(
        _attach(
            client, guard, holder, "definition", None, input_values={"history": "${secret:TOKEN}"}
        ),
        "The input 'history' cannot name a secret (${secret:NAME})",
    )
    # the inputs and the loop of the action that runs: only on a node scope
    _refused(
        _attach(client, guard, holder, "definition", None, input_values={"rounds": "${input.max}"}),
        "The input 'rounds' cannot read ${input.max} on a definition",
    )
    _refused(
        _attach(
            client, guard, holder, "definition", None, input_values={"history": "${loop.item}"}
        ),
        "The input 'history' cannot read ${loop.item} on a definition",
    )
    pipeline = build_pipeline(client, 1, name="Release")
    stage = pipeline["stages"][0][0]
    _refused(
        _attach(
            client, guard, pipeline, "stage", stage["id"], input_values={"history": "${input.x}"}
        ),
        "The input 'history' cannot read ${input.x} on a stage",
    )
    assert client.get(f"{ATTACHMENTS}?pipeline_id={pipeline['id']}").json() == []
    # the same refusals on the PUT of a place that exists
    place = _attach(client, guard, pipeline, "stage", stage["id"]).json()
    _refused(
        client.put(
            f"{ATTACHMENTS}/{place['id']}/inputs",
            json={"input_values": {"history": "${loop.index}"}},
        ),
        "The input 'history' cannot read ${loop.index} on a stage",
    )
    # on a node of an action both are values of the action that runs
    on_node = _attach(
        client,
        guard,
        holder,
        "node",
        summarise["id"],
        input_values={"history": "${input.max} ${loop.item}"},
    )
    assert on_node.status_code == 201, on_node.text


def test_runs_action_id_is_the_action_of_the_published_version(client: TestClient) -> None:
    first, second = _guard_action(client, "First"), _guard_action(client, "Second")
    guard = _guard(client, first)
    assert (guard["action_id"], guard["runs_action_id"]) == (first["id"], first["id"])
    # the draft chooses another action: the places still map the published one's inputs
    changed = client.patch(f"{GUARDS}/{guard['id']}", json={"action_id": second["id"]}).json()
    assert (changed["action_id"], changed["runs_action_id"]) == (second["id"], first["id"])
    paused = client.patch(f"{GUARDS}/{guard['id']}", json={"consequence": "pause"}).json()
    assert paused["runs_action_id"] == first["id"]
    listed = next(g for g in client.get(GUARDS).json() if g["id"] == guard["id"])
    assert listed["runs_action_id"] == first["id"]
    # published: a guard that pauses runs no action
    after = client.post(f"{GUARDS}/{guard['id']}/publish").json()["guard"]
    assert after["runs_action_id"] is None
    # never published: the draft's
    draft = post(
        client,
        GUARDS,
        name="Draft",
        trigger={"type": "event", "events": ["enter"]},
        consequence="run_action",
        action_id=second["id"],
    )
    assert draft["runs_action_id"] == second["id"]
    assert client.get(f"/api/v1/guards/{draft['id']}").json()["runs_action_id"] == second["id"]


def test_published_fallback_is_what_the_published_version_does_not_the_draft(
    client: TestClient,
) -> None:
    """ADR-177 §5.8 (P6): a run freezes the published version, so the sentence on an empty required input names its fallback."""
    guard = _guard(client, _guard_action(client), fallback="abort")
    assert (guard["fallback"], guard["published_fallback"]) == ("abort", "abort")
    # the draft changes the fallback: what is published still decides where the guard is attached
    changed = client.patch(f"{GUARDS}/{guard['id']}", json={"fallback": "continue"}).json()
    assert (changed["fallback"], changed["published_fallback"]) == ("continue", "abort")
    assert client.get(f"{GUARDS}/{guard['id']}").json()["published_fallback"] == "abort"
    listed = next(g for g in client.get(GUARDS).json() if g["id"] == guard["id"])
    assert listed["published_fallback"] == "abort"
    assert client.get(f"/api/v1/guards/{guard['id']}").json()["published_fallback"] == "abort"
    # published again: the new version's
    after = client.post(f"{GUARDS}/{guard['id']}/publish").json()["guard"]
    assert after["published_fallback"] == "continue"
    # back to version 1 (a rollback): its fallback again
    again = client.post(f"{GUARDS}/{guard['id']}/versions/1/republish").json()["guard"]
    assert again["published_fallback"] == "abort"
    # never published: there is none, whatever the draft says
    draft = post(
        client,
        GUARDS,
        name="Draft",
        trigger={"type": "event", "events": ["enter"]},
        consequence="pause",
        fallback="abort",
    )
    assert (draft["fallback"], draft["published_fallback"]) == ("abort", None)
    assert client.get(f"{GUARDS}/{draft['id']}").json()["published_fallback"] is None


def test_the_change_log_names_the_mapped_inputs_never_their_texts_and_the_change_is_announced(
    client: TestClient,
) -> None:
    holder, _summarise = _watched_action(client)
    guard = _guard(client, _guard_action(client))
    place = _attach(
        client, guard, holder, "definition", None, input_values={"history": SECRET_TEXT}
    ).json()
    events: list[tuple[str, dict[str, Any]]] = []
    bus = client.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish

    def spy(event_type: str, data: dict[str, Any]) -> Any:
        events.append((event_type, data))
        return original(event_type, data)

    bus.publish = spy
    url = f"{ATTACHMENTS}/{place['id']}/inputs"
    body = {"input_values": {"history": SECRET_TEXT, "rounds": f"{SECRET_TEXT} 2"}}
    assert client.put(url, json=body).status_code == 200
    assert client.put(url, json=body).status_code == 200  # the same mapping again: nothing changed
    assert (
        "guards.changed",
        {"guard_id": guard["id"], "graph_id": holder["id"], "pipeline_id": holder["id"]},
    ) in events

    log = list(reversed(client.get(f"{GUARDS}/{guard['id']}/changes").json()["items"]))
    where = {"holder": "Analyze", "holder_kind": "action", "scope_type": "definition"}
    assert [(e["kind"], e["data"]) for e in log if e["kind"] in ("attached", "inputs_mapped")] == [
        ("attached", {**where, "inputs": ["history"]}),
        ("inputs_mapped", {**where, "inputs": ["rounds"]}),
    ]
    held = list(reversed(client.get(f"/api/actions/{holder['id']}/changes").json()["items"]))
    assert [(e["kind"], e["data"]) for e in held if e["kind"].startswith("guard_")] == [
        (
            "guard_attached",
            {"guard": "Logic health", "scope_type": "definition", "inputs": ["history"]},
        ),
        (
            "guard_inputs_mapped",
            {"guard": "Logic health", "scope_type": "definition", "inputs": ["rounds"]},
        ),
    ]
    assert SECRET_TEXT not in json.dumps(log) + json.dumps(held)


def test_a_run_freezes_the_mapping_it_starts_with(
    client: TestClient, migrated_settings: Settings
) -> None:
    holder, summarise = _watched_action(client)
    action = _guard_action(client)
    guard = _guard(client, action)
    place = _attach(
        client,
        guard,
        holder,
        "node",
        summarise["id"],
        input_values={"history": "${node:Summarise.output}"},
    ).json()
    plain = _attach(client, _guard(client, None, name="Plain"), holder, "definition", None).json()

    async def frozen() -> dict[str, Any]:
        snapshot: dict[str, Any] = {"id": holder["id"]}
        async with db_session_context(migrated_settings) as session:
            await freeze_guards(session, snapshot)
        return snapshot

    snapshot = client.portal.call(frozen)  # type: ignore[union-attr]
    by_place = {g["id"]: g for g in snapshot["guards"]}
    assert by_place[place["id"]]["input_values"] == {
        "history": f"${{node:{summarise['id']}.output}}"
    }
    assert by_place[place["id"]]["definition_id"] == action["id"]
    assert by_place[plain["id"]]["input_values"] == {}
    # a change after the start does not reach the snapshot that was taken
    client.put(f"{ATTACHMENTS}/{place['id']}/inputs", json={"input_values": {}})
    assert by_place[place["id"]]["input_values"] != {}
    again = client.portal.call(frozen)  # type: ignore[union-attr]
    assert next(g for g in again["guards"] if g["id"] == place["id"])["input_values"] == {}


def test_mcp_lists_the_mapping_of_a_place(client: TestClient) -> None:
    holder, _summarise = _watched_action(client)
    guard = _guard(client, _guard_action(client))
    _attach(client, guard, holder, "definition", None, input_values={"history": "${card.title}"})
    response = client.post(
        "/mcp",
        headers={**HEADERS, "Accept": "application/json, text/event-stream"},
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {"name": "list_guards", "arguments": {"action_definition": holder["id"]}},
        },
    )
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    listed = result.get("structuredContent", {}).get("result") or json.loads(
        result["content"][0]["text"]
    )
    assert [g["runs_action_id"] for g in listed] == [guard["runs_action_id"]]
    assert listed[0]["attachments"][0]["input_values"] == {"history": "${card.title}"}
