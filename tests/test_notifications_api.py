"""Sending a notification from outside: ``POST /api/notifications``, ``POST /api/v1/notifications`` and the MCP tool ``send_notification``.
The gates are the ones of every other route (the access gate of the browser, the API token of the integration API and of MCP)."""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.notifications import EVENT, TEXT_LIMIT
from tests.test_mcp import _call as mcp_call

TOKEN = "notify-token-" + "x" * 30
HEADERS = {"Authorization": f"Bearer {TOKEN}", "Accept": "application/json, text/event-stream"}

Published = list[tuple[str, dict[str, Any]]]


@pytest.fixture
def api(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _sent(api: TestClient) -> list[dict[str, Any]]:
    """What the bus carried: the spy of ``published`` is not used here, the token header is."""
    return api._sent  # type: ignore[attr-defined,no-any-return]


@pytest.fixture(autouse=True)
def _spy(api: TestClient) -> None:
    bus = api.app.state.event_bus  # type: ignore[attr-defined]
    original = bus.publish
    seen: list[dict[str, Any]] = []

    def watch(event_type: str, data: dict[str, Any]) -> Any:
        if event_type == EVENT:
            seen.append(data)
        return original(event_type, data)

    bus.publish = watch
    api._sent = seen  # type: ignore[attr-defined]


@pytest.mark.parametrize("path", ["/api/notifications", "/api/v1/notifications"])
def test_a_notification_sent_over_the_api_is_published_and_answered(
    api: TestClient, path: str
) -> None:
    response = api.post(
        path, json={"type": "info", "text": "Backup finished", "link": "/executions"}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert (body["type"], body["text"], body["link"]) == ("info", "Backup finished", "/executions")
    assert (body["kind"], body["params"]) == ("message", {})
    assert _sent(api) == [body]


def test_the_link_is_optional(api: TestClient) -> None:
    response = api.post("/api/notifications", json={"type": "success", "text": "Done"})
    assert response.status_code == 200 and response.json()["link"] is None


def test_a_long_text_is_cut_to_its_limit(api: TestClient) -> None:
    response = api.post("/api/notifications", json={"type": "info", "text": "y" * 5000})
    assert response.status_code == 200 and response.json()["text"] == "y" * TEXT_LIMIT


@pytest.mark.parametrize(
    "body",
    [
        {"type": "debug", "text": "x"},
        {"type": "info", "text": ""},
        {"type": "info"},
        {"text": "x"},
        {"type": "info", "text": "x", "link": "//evil.example"},
        {"type": "info", "text": "x", "link": "https://evil.example/x"},
        {"type": "info", "text": "x", "link": "javascript:alert(1)"},
        {"type": "info", "text": "x", "colour": "red"},
    ],
)
def test_a_bad_type_text_or_link_is_a_422_and_nothing_is_published(
    api: TestClient, body: dict[str, Any]
) -> None:
    for path in ("/api/notifications", "/api/v1/notifications"):
        assert api.post(path, json=body).status_code == 422, (path, body)
    assert _sent(api) == []


def test_the_html_of_a_text_is_kept_as_text_for_the_page_to_show_as_text(api: TestClient) -> None:
    response = api.post("/api/notifications", json={"type": "info", "text": "<b>x</b>"})
    assert response.json()["text"] == "<b>x</b>", (
        "stored and sent as plain text; the page uses textContent"
    )


def test_the_integration_api_and_mcp_need_the_token(migrated_settings: Settings) -> None:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": "k" * 40})
    with TestClient(_create_app(settings)) as bare:
        assert (
            bare.post("/api/v1/notifications", json={"type": "info", "text": "x"}).status_code
            == 401
        )
        assert (
            bare.post("/api/notifications", json={"type": "info", "text": "x"}).status_code == 401
        )
        response = bare.post(
            "/mcp",
            headers={"Accept": HEADERS["Accept"]},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert response.status_code == 401


def test_the_mcp_tool_sends_and_refuses_like_the_api(api: TestClient) -> None:
    failed, sent = mcp_call(
        api, "send_notification", type="warning", text="Look here", link="/executions"
    )
    assert failed is False
    assert (sent["type"], sent["text"], sent["link"]) == ("warning", "Look here", "/executions")
    assert _sent(api) == [sent]
    for arguments in (
        {"type": "loud", "text": "x"},
        {"type": "info", "text": ""},
        {"type": "info", "text": "x", "link": "http://evil.example"},
    ):
        failed, message = mcp_call(api, "send_notification", **arguments)
        assert failed is True and "send_notification" in message
    assert len(_sent(api)) == 1


def test_the_mcp_tool_is_listed_with_its_text(api: TestClient) -> None:
    response = api.post(
        "/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}
    )
    tools = {t["name"]: t for t in response.json()["result"]["tools"]}
    tool = tools["send_notification"]
    assert "temporary" in tool["description"] or "Only temporary" in tool["description"]
    assert set(tool["inputSchema"]["required"]) == {"type", "text"}
