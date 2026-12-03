"""A secret typed into a node (ADR-101, ADR-102): the value of a stored credential and the known token shapes are ERRORS that block the
publication (acknowledging does not help); a bearer line or a ``password=`` assignment stays a warning the owner confirms. A setting that holds
a token shape is not even saved. The messages name the field and the credential or the kind, never the text."""

from __future__ import annotations

import json
import logging
import sqlite3
import uuid
from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import connect, graph_url, kind_of, node, post

TOKEN = "plaintext-check-token-" + "x" * 20
HEADERS = {"Authorization": f"Bearer {TOKEN}"}
STORED = "Zx9-stored-VALUE-4711"
GITHUB = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"
BEARER_ONLY = "abcdef0123456789abcdef"  # a bearer token of no known shape: only a heuristic finding


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "http_allow_private_networks": True}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as client:
        yield client


def _action(
    client: TestClient, kind: str = "http", **config: Any
) -> tuple[dict[str, Any], dict[str, Any]]:
    """An action trigger -> one node of ``kind`` with this configuration -> output; returns (the action, the node)."""
    action = post(client, "/api/actions", name=f"A {uuid.uuid4().hex[:6]}")
    trigger, output = kind_of(client, action, "trigger"), kind_of(client, action, "output")
    for edge in client.get(graph_url(action)).json()["edges"]:
        client.delete(f"{graph_url(action)}/edges/{edge['id']}")
    item = node(client, action, kind, name="Call", config=config)
    connect(client, action, trigger, "out", item, "in")
    connect(client, action, item, "pass", output, "pass")
    return action, item


def _force(settings: Settings, node_id: str, **config: Any) -> None:
    """Write the configuration of a node straight into the database, past the check of a save: what a draft held before ADR-102."""
    with sqlite3.connect(settings.database_url.split("///", 1)[1]) as conn:
        stored = json.loads(
            conn.execute("SELECT config FROM graph_nodes WHERE id = ?", (node_id,)).fetchone()[0]
            or "{}"
        )
        conn.execute(
            "UPDATE graph_nodes SET config = ? WHERE id = ?",
            (json.dumps({**stored, **config}), node_id),
        )


def _findings(client: TestClient, action: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(f"/api/actions/{action['id']}/check")
    assert response.status_code == 200, response.text
    found = response.json()["findings"]
    assert isinstance(found, list)
    return found


def _secret_findings(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    codes = {"secret_value_in_text", "secret_in_plaintext", "secret_assigned_in_plaintext"}
    return [f for f in found if f["code"] in codes]


def _store(client: TestClient, name: str, value: str) -> None:
    assert client.put(f"/api/secrets/{name}", json={"value": value}).status_code in (200, 201)


def test_the_value_of_a_stored_credential_in_a_text_is_a_blocking_error_naming_the_field_and_the_credential_never_the_value(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _store(api, "SERVICE_KEY", STORED)
    action, _ = _action(api, url=f"http://example.test/?key={STORED}")
    caplog.set_level(logging.DEBUG)
    caplog.clear()  # what the test typed in was logged by the database layer; the check itself must log nothing of it
    found = _secret_findings(_findings(api, action))
    assert [(f["level"], f["code"], f["node_name"], f["blocking"]) for f in found] == [
        ("error", "secret_value_in_text", "Call", True)
    ]
    assert found[0]["message"] == (
        "the field 'url' contains the value of the credential 'SERVICE_KEY': use a reference (${secret:SERVICE_KEY}) instead"
    )
    everything = api.get(f"/api/actions/{action['id']}/check").text + caplog.text
    assert STORED not in everything


def test_a_stored_value_that_is_short_is_not_looked_for(api: TestClient) -> None:
    _store(api, "PIN", "1234")
    action, _ = _action(api, url="http://example.test/?pin=1234")
    assert _secret_findings(_findings(api, action)) == []


def test_a_token_shape_in_an_old_draft_is_a_blocking_error_naming_the_kind_and_never_the_token(
    api: TestClient, migrated_settings: Settings
) -> None:
    action, item = _action(api, url="http://example.test/")
    _force(
        migrated_settings, item["id"], headers=f"X-Key: {GITHUB}"
    )  # a save refuses it now (below)
    found = _secret_findings(_findings(api, action))
    assert [(f["level"], f["code"], f["blocking"]) for f in found] == [
        ("error", "secret_in_plaintext", True)
    ]
    assert (
        "the field 'headers' looks like a GitHub token written in plain text" in found[0]["message"]
    )
    assert "use a stored credential" in found[0]["message"]
    assert GITHUB not in found[0]["message"] and GITHUB[:8] not in found[0]["message"]
    assert GITHUB not in api.get(f"/api/actions/{action['id']}/check").text


def test_a_bearer_line_and_a_password_assignment_stay_warnings_the_owner_confirms(
    api: TestClient,
) -> None:
    action, _ = _action(
        api, url="http://example.test/", headers=f"Authorization: Bearer {BEARER_ONLY}"
    )
    found = _secret_findings(_findings(api, action))
    assert [(f["level"], f["code"], f["blocking"]) for f in found] == [
        ("warning", "secret_assigned_in_plaintext", False)
    ]
    assert "a bearer token" in found[0]["message"] and BEARER_ONLY not in found[0]["message"]
    script, _ = _action(
        api,
        "code",
        language="sh",
        code="curl -u admin --data password=hunter22hunter http://example.test",
    )
    messages = [f["message"] for f in _secret_findings(_findings(api, script))]
    assert any("a value assigned to 'password'" in m for m in messages), messages
    agent, _ = _action(api, "agent", user_prompt="Never print password=hunter22hunter anywhere")
    assert (
        _secret_findings(_findings(api, agent)) == []
    )  # the prose of a prompt is not searched for assignments


def test_references_and_placeholders_are_not_flagged(api: TestClient) -> None:
    _store(api, "SERVICE_KEY", STORED)
    action, _ = _action(
        api,
        url="http://example.test/?key=${secret:SERVICE_KEY}",
        headers="Authorization: Bearer ${secret:SERVICE_KEY}\nX-Token: <your-token>\nX-Other: token=changeme123",
    )
    assert _secret_findings(_findings(api, action)) == []


def test_a_mock_is_not_looked_at(api: TestClient) -> None:
    action, item = _action(api, url="http://example.test/")
    mock = {
        "enabled": True,
        "outcome": "pass",
        "output": f"created with {GITHUB}",
        "data": {"token": GITHUB},
    }
    assert (
        api.patch(f"{graph_url(action)}/nodes/{item['id']}", json={"mock": mock}).status_code == 200
    )
    assert _secret_findings(_findings(api, action)) == []


def test_publishing_over_a_secret_in_plain_text_is_refused_even_when_the_findings_are_acknowledged(
    api: TestClient,
) -> None:
    _store(api, "SERVICE_KEY", STORED)
    action, _ = _action(api, url=f"http://example.test/?key={STORED}")
    for body in (None, {"acknowledge": True}):
        refused = api.post(f"/api/actions/{action['id']}/publish", json=body)
        assert refused.status_code == 409, refused.text
        payload = refused.json()
        assert payload["code"] == "secret_in_plaintext"
        assert "secret_value_in_text" in [f["code"] for f in payload["findings"]]
        assert STORED not in refused.text
    assert (
        api.get(graph_url(action)).json()["graph"]["published_version"] is None
    )  # nothing published


def test_a_warning_alone_still_needs_the_owners_confirmation_and_then_publishes(
    api: TestClient,
) -> None:
    action, _ = _action(
        api, url="http://example.test/", headers=f"Authorization: Bearer {BEARER_ONLY}"
    )
    refused = api.post(f"/api/actions/{action['id']}/publish")
    assert refused.status_code == 409
    assert refused.json()["code"] == "findings"
    accepted = api.post(f"/api/actions/{action['id']}/publish", json={"acknowledge": True})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"]["number"] == 1


def test_a_token_shape_is_refused_when_a_setting_is_saved_and_the_message_never_holds_it(
    api: TestClient,
) -> None:
    action, item = _action(api, url="http://example.test/")
    for field, text in (
        ("headers", f"X-Key: {GITHUB}"),
        ("url", f"http://example.test/?t={GITHUB}"),
        ("body", f'{{"key": "{GITHUB}"}}'),
    ):
        refused = api.patch(
            f"{graph_url(action)}/nodes/{item['id']}", json={"config": {field: text}}
        )
        assert refused.status_code == 422, (field, refused.text)
        assert "looks like a GitHub token written in plain text" in refused.text
        assert "credential store" in refused.text
        assert GITHUB not in refused.text and GITHUB[:8] not in refused.text
    stored = next(n for n in api.get(graph_url(action)).json()["nodes"] if n["id"] == item["id"])
    assert GITHUB not in json.dumps(stored["config"])  # nothing of it was stored
    ok = api.patch(
        f"{graph_url(action)}/nodes/{item['id']}",
        json={"config": {"headers": "X-Key: ${secret:SERVICE_KEY}"}},
    )
    assert ok.status_code == 200, ok.text  # a reference is what is asked for


def test_the_default_of_a_trigger_input_and_a_mapping_refuse_a_token_shape_too(
    api: TestClient,
) -> None:
    action = post(api, "/api/actions", name="Defaults")
    trigger = kind_of(api, action, "trigger")
    refused = api.patch(
        f"{graph_url(action)}/nodes/{trigger['id']}",
        json={
            "config": {
                "inputs": [{"name": "key", "type": "text", "required": False, "default": GITHUB}]
            }
        },
    )
    assert refused.status_code == 422, refused.text
    assert GITHUB not in refused.text


def test_the_kinds_whose_texts_configure_a_call_or_a_script_are_read_from_their_manifests() -> None:
    """The bearer line and the ``password=`` assignment are looked for in the texts of exactly the kinds that ``preflight.py`` named before the
    manifest said it (ADR-079 addendum 1: the generic layer names no tool kind): the two call and script kinds and their tool variants (the HTTP tool keeps the check for the description, the Keenable tool brings its own);
    the prose of an agent, an If or a Set is not searched."""
    from openartifact.graph.node_types import NODE_TYPES
    from openartifact.graph.preflight import _config_texts

    said = {str(k.value) for k in NODE_TYPES if _config_texts(str(k.value))}
    assert said == {"http", "code", "script", "http_tool", "code_tool", "keenable_search"}
    assert _config_texts("no_such_kind") is False
