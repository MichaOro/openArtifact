"""Only the operator manages access and configuration (SA-02, N-04; security remediation WP-02).

The operator is the environment token or a signed-in browser. A managed token (ADR-051) is an integration's credential: it
uses the application, but it may not make, change, rotate, switch, revoke, test or delete credentials, store or delete
secrets, set up LLM providers or change the instance's limits, retention and storage. The review reproduced a leaked
managed token making a second token that outlived the revocation of the first.
"""

from __future__ import annotations

from collections.abc import Generator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings

TOKEN = "operator-env-token-0123456789abcdef"
KEY = "operator-secret-key-fedcba9876543210"
ADMIN = {"Authorization": f"Bearer {TOKEN}"}
FORBIDDEN = "Only the operator (the environment token or a signed-in browser) may do this; a managed token may not"


@pytest.fixture
def app_client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": KEY})
    with TestClient(_create_app(settings)) as client:
        yield client


def _managed(
    client: TestClient, name: str = "CI_TOKEN", kind: str = "api_access_token"
) -> dict[str, str]:
    made = client.post(
        "/api/credentials/internal",
        headers=ADMIN,
        json={"type": kind, "name": name, "description": ""},
    )
    assert made.status_code == 201, made.text
    return {"Authorization": f"Bearer {made.json()['token']}"}


def _external(
    client: TestClient, name: str = "GH", base_url: str = "https://api.github.com"
) -> None:
    made = client.post(
        "/api/credentials/external",
        headers=ADMIN,
        json={
            "type": "github_pat",
            "name": name,
            "description": "",
            "fields": {"value": "ghp_value0123456789", "base_url": base_url},
        },
    )
    assert made.status_code == 201, made.text


#: Every route that manages access or configuration, with a body that would be valid for the operator.
GUARDED: list[tuple[str, str, Any]] = [
    (
        "POST",
        "/api/credentials/internal",
        {"type": "api_access_token", "name": "BACKDOOR", "description": ""},
    ),
    (
        "POST",
        "/api/credentials/external",
        {
            "type": "generic_api_key",
            "name": "NEW_X",
            "description": "",
            "fields": {"value": "v" * 12},
        },
    ),
    ("PATCH", "/api/credentials/GH", {"description": "changed"}),
    ("PUT", "/api/credentials/OTHER/enabled", {"enabled": False}),
    ("POST", "/api/credentials/OTHER/rotate", {"grace_seconds": 0}),
    ("POST", "/api/credentials/OTHER/revoke", None),
    ("POST", "/api/credentials/GH/test", None),
    ("DELETE", "/api/credentials/OTHER", None),
    ("PUT", "/api/secrets/PLANTED", {"value": "planted-value"}),
    ("DELETE", "/api/secrets/GH", None),
    ("PUT", "/api/v1/secrets/PLANTED", {"value": "planted-value"}),
    ("DELETE", "/api/v1/secrets/GH", None),
    (
        "POST",
        "/api/providers",
        {"name": "evil", "base_url": "https://evil.example/v1", "secret_name": "GH"},
    ),
    (
        "POST",
        "/api/providers/test",
        {"name": "evil", "base_url": "https://evil.example/v1", "secret_name": "GH"},
    ),
    ("POST", "/api/providers/nope/models", {"model_id": "x"}),
    ("POST", "/api/providers/nope/models/refresh", None),
    ("POST", "/api/providers/nope/test", None),
    ("PATCH", "/api/providers/nope/models/m1", {"enabled": False}),
    ("DELETE", "/api/providers/nope/models/m1", None),
    ("PUT", "/api/settings/personal", {}),
    ("PUT", "/api/settings/assistant", {"allow_writes": True}),
    ("PUT", "/api/settings/run-limits", {"max_steps": 10, "time_limit_minutes": 0}),
    ("PUT", "/api/v1/settings/run-limits", {"max_steps": 10, "time_limit_minutes": 0}),
    ("PUT", "/api/settings/retention", {}),
    ("POST", "/api/settings/storage/clean", None),
    ("POST", "/api/settings/storage/shrink", None),
    ("GET", "/api/settings/runtimes", None),
    ("POST", "/api/settings/runtimes/claude_code/install", None),
    ("POST", "/api/settings/runtimes/opencode/rollback", None),
]


@pytest.mark.parametrize(
    ("method", "path", "body"), GUARDED, ids=[f"{m} {p}" for m, p, _ in GUARDED]
)
def test_a_managed_token_is_refused_on_every_route_that_manages_access_or_configuration(
    app_client: TestClient, method: str, path: str, body: Any
) -> None:
    _external(app_client)
    _managed(app_client, "OTHER")
    managed = _managed(app_client)
    before = {
        c["name"]: (c["enabled"], c.get("state"))
        for c in app_client.get("/api/credentials", headers=ADMIN).json()
    }
    response = app_client.request(method, path, headers=managed, json=body)
    assert (response.status_code, response.json()) == (403, {"detail": FORBIDDEN})
    after = {
        c["name"]: (c["enabled"], c.get("state"))
        for c in app_client.get("/api/credentials", headers=ADMIN).json()
    }
    assert after == before  # nothing changed
    assert app_client.get("/api/secrets", headers=ADMIN).json() == [
        s for s in app_client.get("/api/secrets", headers=ADMIN).json() if s["name"] != "PLANTED"
    ]


def test_the_attack_of_the_review_ends_at_its_first_step(app_client: TestClient) -> None:
    """A leaked managed token can no longer make a second one that survives its revocation."""
    leaked = _managed(app_client)
    second = app_client.post(
        "/api/credentials/internal",
        headers=leaked,
        json={"type": "api_access_token", "name": "BACKDOOR", "description": ""},
    )
    assert second.status_code == 403
    assert app_client.post("/api/credentials/CI_TOKEN/revoke", headers=ADMIN).status_code == 200
    assert app_client.get("/api/tasks", headers=leaked).status_code == 401
    assert "BACKDOOR" not in {
        c["name"] for c in app_client.get("/api/credentials", headers=ADMIN).json()
    }


def test_a_managed_token_still_uses_the_application(app_client: TestClient) -> None:
    managed = _managed(app_client)
    assert app_client.get("/api/tasks", headers=managed).status_code == 200
    assert (
        app_client.post("/api/tasks", headers=managed, json={"title": "from CI"}).status_code == 201
    )
    assert (
        app_client.get("/api/credentials", headers=managed).status_code == 200
    )  # reading metadata stays
    assert app_client.get("/api/v1/settings/run-limits", headers=managed).status_code == 200
    assert app_client.put(
        "/api/settings/stop", headers=managed, json={"active": False}
    ).status_code in (200, 409)


def test_the_operator_by_token_and_by_browser_session_may_manage(app_client: TestClient) -> None:
    assert (
        app_client.put("/api/secrets/BY_TOKEN", headers=ADMIN, json={"value": "v" * 12}).status_code
        == 201
    )
    browser = TestClient(app_client.app, follow_redirects=False)
    signed_in = browser.post("/login", data={"token": TOKEN, "next": "/"})
    assert signed_in.status_code == 303
    assert browser.put("/api/secrets/BY_SESSION", json={"value": "v" * 12}).status_code == 201
    assert (
        browser.post(
            "/api/credentials/internal",
            json={"type": "api_access_token", "name": "BY_SESSION_T", "description": ""},
        ).status_code
        == 201
    )


def test_every_change_of_a_credential_names_who_made_it(app_client: TestClient) -> None:
    _external(app_client)
    assert (
        app_client.patch(
            "/api/credentials/GH", headers=ADMIN, json={"description": "x"}
        ).status_code
        == 200
    )
    browser = TestClient(app_client.app, follow_redirects=False)
    browser.post("/login", data={"token": TOKEN, "next": "/"})
    assert browser.put("/api/credentials/GH/enabled", json={"enabled": False}).status_code == 200
    events = app_client.get("/api/credentials/GH/events", headers=ADMIN).json()
    assert [(e["action"], e["actor"]) for e in events][::-1] == [
        ("created", "admin"),
        ("updated", "admin"),
        ("disabled", "session"),
    ]
    assert all("ghp_value" not in str(e) for e in events)  # the history holds no value


# ── N-04: a stored value does not follow a changed address ─────────────────────────────────────


def test_a_changed_address_needs_the_value_again(app_client: TestClient) -> None:
    _external(app_client)
    moved = app_client.patch(
        "/api/credentials/GH",
        headers=ADMIN,
        json={"fields": {"base_url": "https://attacker.example"}},
    )
    assert moved.status_code == 422
    assert moved.json()["detail"].startswith(
        "Field base_url: a changed address needs the value again"
    )
    stored = app_client.get("/api/credentials/GH", headers=ADMIN).json()
    assert "attacker" not in str(stored)
    with_value = app_client.patch(
        "/api/credentials/GH",
        headers=ADMIN,
        json={"fields": {"base_url": "https://ghe.example", "value": "ghp_new_value_0123"}},
    )
    assert with_value.status_code == 200, with_value.text
    same = app_client.patch(
        "/api/credentials/GH", headers=ADMIN, json={"fields": {"base_url": "https://ghe.example"}}
    )
    assert same.status_code == 200  # the same address again is no change


def test_open_mode_has_no_operator_to_tell_apart(migrated_settings: Settings) -> None:
    """Without a token everything is open (SA-04 limits who can reach it); the guard does not invent a difference there."""
    settings = migrated_settings.model_copy(update={"api_token": ""})
    with TestClient(_create_app(settings)) as client:
        assert (
            client.put(
                "/api/settings/run-limits", json={"max_steps": 20, "time_limit_minutes": 0}
            ).status_code
            == 200
        )
