"""The publish check warns about a secret typed into a node (ADR-101): the value of a stored credential and the known token shapes, as warnings
the owner confirms, naming the credential or the kind and never the text."""

from __future__ import annotations

import logging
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


def _findings(client: TestClient, action: dict[str, Any]) -> list[dict[str, Any]]:
    response = client.get(f"/api/actions/{action['id']}/check")
    assert response.status_code == 200, response.text
    found = response.json()["findings"]
    assert isinstance(found, list)
    return found


def _secret_findings(found: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [f for f in found if f["code"] in {"secret_value_in_text", "secret_in_plaintext"}]


def _store(client: TestClient, name: str, value: str) -> None:
    assert client.put(f"/api/secrets/{name}", json={"value": value}).status_code in (200, 201)


def test_the_value_of_a_stored_credential_in_a_text_is_a_warning_naming_the_credential_and_never_the_value(
    api: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    _store(api, "SERVICE_KEY", STORED)
    action, _ = _action(api, url=f"http://example.test/?key={STORED}")
    caplog.set_level(logging.DEBUG)
    caplog.clear()  # what the test typed in was logged by the database layer; the check itself must log nothing of it
    found = _secret_findings(_findings(api, action))
    assert [(f["level"], f["code"], f["node_name"]) for f in found] == [
        ("warning", "secret_value_in_text", "Call")
    ]
    assert found[0]["message"] == (
        "a text contains the value of the credential 'SERVICE_KEY': use a reference (${secret:SERVICE_KEY}) instead"
    )
    everything = api.get(f"/api/actions/{action['id']}/check").text + caplog.text
    assert STORED not in everything


def test_a_stored_value_that_is_short_is_not_looked_for(api: TestClient) -> None:
    _store(api, "PIN", "1234")
    action, _ = _action(api, url="http://example.test/?pin=1234")
    assert _secret_findings(_findings(api, action)) == []


def test_a_token_shape_is_a_warning_naming_the_kind_and_never_the_token(api: TestClient) -> None:
    action, _ = _action(api, url="http://example.test/", headers=f"Authorization: Bearer {GITHUB}")
    found = _secret_findings(_findings(api, action))
    assert {f["code"] for f in found} == {"secret_in_plaintext"}
    messages = " | ".join(f["message"] for f in found)
    assert "a GitHub token" in messages and "a bearer token" in messages
    assert all(GITHUB not in f["message"] and GITHUB[:8] not in f["message"] for f in found)
    assert GITHUB not in api.get(f"/api/actions/{action['id']}/check").text


def test_a_password_assignment_in_a_script_is_found_but_not_in_a_prompt(api: TestClient) -> None:
    action, _ = _action(
        api,
        "code",
        language="sh",
        code="curl -u admin --data password=hunter22hunter http://example.test",
    )
    messages = [f["message"] for f in _secret_findings(_findings(api, action))]
    assert any("a value assigned to 'password'" in m for m in messages), messages
    prose, _ = _action(
        api, "code", language="sh", code="echo 'the password=hunter22hunter is in the prose'"
    )
    assert _secret_findings(_findings(api, prose))  # a script is configuration: found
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


def test_publishing_over_the_warning_needs_the_owners_confirmation_like_any_warning(
    api: TestClient,
) -> None:
    action, _ = _action(api, url=f"http://example.test/?key={GITHUB}")
    refused = api.post(f"/api/actions/{action['id']}/publish")
    assert refused.status_code == 409
    body = refused.json()
    assert body["code"] == "findings"
    assert "secret_in_plaintext" in [f["code"] for f in body["findings"]]
    assert GITHUB not in refused.text
    accepted = api.post(f"/api/actions/{action['id']}/publish", json={"acknowledge": True})
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["version"]["number"] == 1
