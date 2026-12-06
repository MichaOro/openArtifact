"""The security events (SA-05, security remediation WP-06): what is recorded, by whom, and that no value ever is."""

from __future__ import annotations

import asyncio
import json
import logging
import sqlite3
from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.security_events import REFUSALS_PER_MINUTE, clean_detail
from tests.helpers import build_pipeline, make_task, wait_for_run
from tests.test_execution_nodes import _definition, _start, _use, _work

TOKEN = "events-env-token-0123456789abcdef"
KEY = "events-secret-key-fedcba9876543210"
ADMIN = {"Authorization": f"Bearer {TOKEN}"}
VALUE = "the-stored-value-9f8e7d6c5b4a"


@pytest.fixture
def secured(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(update={"api_token": TOKEN, "secret_key": KEY})
    with TestClient(_create_app(settings), follow_redirects=False) as client:
        yield client


def _events(client: TestClient, **query: Any) -> list[dict[str, Any]]:
    response = client.get("/api/security-events", headers=ADMIN, params=query)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def _table(settings: Settings) -> str:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        return json.dumps(db.execute("SELECT * FROM security_events").fetchall())


def test_sign_ins_and_sign_outs_are_recorded_with_the_address_and_never_the_token(
    secured: TestClient,
) -> None:
    assert (
        secured.post("/login", data={"token": "wrong-" + "x" * 30, "next": "/"}).status_code == 401
    )
    assert secured.post("/login", data={"token": TOKEN, "next": "/"}).status_code == 303
    assert secured.post("/logout").status_code == 303
    found = [(e["action"], e["outcome"], e["actor"]) for e in _events(secured)][::-1]
    assert found == [
        ("login.token", "refused", "anonymous"),
        ("login.token", "ok", "session"),
        ("logout", "ok", "session"),
    ]
    assert _events(secured)[0]["detail"]["client"] == "testclient"
    table = _table(secured.app.state.settings)  # type: ignore[attr-defined]
    assert TOKEN not in table and "wrong-" not in table


def test_a_refused_token_is_recorded_and_a_flood_stays_bounded_in_the_table(
    secured: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.INFO, logger="openartifact.security"):
        for _ in range(REFUSALS_PER_MINUTE + 10):
            assert (
                secured.get("/api/tasks", headers={"Authorization": "Bearer nope"}).status_code
                == 401
            )
    stored = [e for e in _events(secured, limit=500) if e["action"] == "auth.refused"]
    assert len(stored) <= REFUSALS_PER_MINUTE  # the table is bounded per minute
    lines = [r.getMessage() for r in caplog.records if r.name == "openartifact.security"]
    assert (
        sum('"security_event": "auth.refused"' in line for line in lines)
        == REFUSALS_PER_MINUTE + 10
    )  # the log line every time
    assert stored[0]["target"] == "/api/tasks" and "nope" not in json.dumps(stored)


def test_every_change_of_a_credential_and_its_refusal_is_recorded_without_its_value(
    secured: TestClient,
) -> None:
    made = secured.post(
        "/api/credentials/external",
        headers=ADMIN,
        json={
            "type": "generic_api_key",
            "name": "SOME_KEY",
            "description": "",
            "fields": {"value": VALUE},
        },
    )
    assert made.status_code == 201
    token = secured.post(
        "/api/credentials/internal",
        headers=ADMIN,
        json={"type": "api_access_token", "name": "CI_T", "description": ""},
    ).json()["token"]
    managed = {"Authorization": f"Bearer {token}"}
    assert secured.delete("/api/credentials/SOME_KEY", headers=managed).status_code == 403
    assert secured.delete("/api/credentials/SOME_KEY", headers=ADMIN).status_code == 204
    found = [(e["action"], e["outcome"], e["actor"], e["target"]) for e in _events(secured)][::-1]
    assert found == [
        ("credential.created", "ok", "admin", "SOME_KEY"),
        ("credential.created", "ok", "admin", "CI_T"),
        ("credential.delete", "refused", "token:CI_T", "SOME_KEY"),
        ("credential.deleted", "ok", "admin", "SOME_KEY"),
    ]
    table = _table(secured.app.state.settings)  # type: ignore[attr-defined]
    assert VALUE not in table and token not in table


def test_secrets_providers_settings_and_sessions_are_recorded(secured: TestClient) -> None:
    assert (
        secured.put("/api/secrets/PLAIN", headers=ADMIN, json={"value": VALUE}).status_code == 201
    )
    assert (
        secured.put("/api/v1/secrets/PLAIN", headers=ADMIN, json={"value": VALUE}).status_code
        == 200
    )
    assert (
        secured.put(
            "/api/settings/run-limits",
            headers=ADMIN,
            json={"max_steps": 50, "time_limit_minutes": 0},
        ).status_code
        == 200
    )
    # the emergency stop is offered only with the personal setting: refused here, and recorded as such
    stop = secured.put("/api/settings/stop", headers=ADMIN, json={"active": True})
    assert stop.status_code == 409
    assert secured.delete("/api/sessions", headers=ADMIN).status_code == 204
    actions = [(e["action"], e["outcome"]) for e in _events(secured)][::-1]
    assert actions == [
        ("secret.store", "ok"),
        ("secret.store", "ok"),
        ("settings.run_limits", "ok"),
        ("settings.stop_switch", "failed"),
        ("session.revoke_others", "ok"),
    ]
    assert VALUE not in _table(secured.app.state.settings)  # type: ignore[attr-defined]


def test_every_run_of_code_is_recorded_with_its_grants_and_without_its_output(
    secured: TestClient,
) -> None:
    assert (
        secured.put("/api/secrets/API_KEY", headers=ADMIN, json={"value": VALUE}).status_code == 201
    )
    secured.headers.update(ADMIN)
    pipeline, task = build_pipeline(secured, stages=1), make_task(secured)
    _use(
        secured, pipeline, _definition(secured, "code", code="echo printed-text", secrets="API_KEY")
    )
    _start(secured, pipeline, task)
    result = _work(wait_for_run(secured, task, "done"))[0]
    assert result["outcome"] == "pass"
    run = next(e for e in _events(secured) if e["action"] == "code.run")
    assert (run["actor"], run["outcome"]) == ("engine", "ok")
    assert (
        run["detail"] | {"exit_code": 0}
        == {
            "kind": "code",
            "runtime": "unsandboxed",  # the test settings run the engine's code as a child (tests/conftest.py)
            "language": "sh",
            "network": False,
            "workspace": "",
            "workspace_access": "",
            "secrets": 1,
            "outcome": "pass",
            "exit_code": 0,
            "timed_out": False,
        }
    )
    table = _table(secured.app.state.settings)  # type: ignore[attr-defined]
    assert "printed-text" not in table and VALUE not in table and "echo" not in table


def test_only_the_operator_reads_the_events(secured: TestClient) -> None:
    token = secured.post(
        "/api/credentials/internal",
        headers=ADMIN,
        json={"type": "api_access_token", "name": "CI_T", "description": ""},
    ).json()["token"]
    assert (
        secured.get(
            "/api/security-events", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 403
    )
    assert secured.get("/api/security-events").status_code == 401


def test_the_events_page_back_and_old_ones_are_pruned(secured: TestClient) -> None:
    for index in range(5):
        secured.put(f"/api/secrets/PAGE_{index}", headers=ADMIN, json={"value": VALUE})
    first = _events(secured, limit=2)
    second = _events(secured, limit=2, before=first[-1]["at"])
    assert (
        len(first) == 2
        and len(second) == 2
        and not {e["id"] for e in first} & {e["id"] for e in second}
    )
    settings = secured.app.state.settings  # type: ignore[attr-defined]
    with sqlite3.connect(settings.data_dir / settings.database_filename) as db:
        old = (datetime.now(UTC) - timedelta(days=400)).replace(tzinfo=None).isoformat(sep=" ")
        db.execute("UPDATE security_events SET at = ? WHERE target = 'PAGE_0'", (old,))
    assert asyncio.run(secured.app.state.security_log.prune()) == 1  # type: ignore[attr-defined]


def test_a_detail_holds_only_short_names_numbers_and_booleans() -> None:
    detail = clean_detail(
        {
            "text": "x" * 500,
            "n": 3,
            "ok": True,
            "nested": {"value": VALUE},
            **{f"k{i}": i for i in range(30)},
        }
    )
    assert len(detail["text"]) == 120 and detail["n"] == 3 and detail["ok"] is True
    assert isinstance(detail["nested"], str) and len(detail) == 16


def test_a_flood_of_anonymous_refusals_does_not_hide_a_known_tokens_refusal(
    secured: TestClient,
) -> None:
    """The independent review: one shared budget let anyone push a managed token's 403 out of the table."""
    token = secured.post(
        "/api/credentials/internal",
        headers=ADMIN,
        json={"type": "api_access_token", "name": "CI_T", "description": ""},
    ).json()["token"]
    for _ in range(REFUSALS_PER_MINUTE + 5):
        secured.get("/api/tasks", headers={"Authorization": "Bearer nope"})
    assert (
        secured.delete(
            "/api/credentials/CI_T", headers={"Authorization": f"Bearer {token}"}
        ).status_code
        == 403
    )
    found = [(e["action"], e["actor"]) for e in _events(secured, limit=500)]
    assert ("credential.delete", "token:CI_T") in found


def _refusals(client: TestClient) -> dict[str, Any]:
    response = client.get("/api/security-events/refusals", headers=ADMIN)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


def test_refused_sign_ins_are_counted_by_kind_and_only_refusals_are(
    secured: TestClient,
) -> None:
    first = _refusals(secured)
    assert first["total"] == 0 and first["by_action"] == {} and first["last_at"] is None
    secured.get("/api/tasks")  # a visitor who has not signed in yet is not a refusal
    for _ in range(3):
        assert (
            secured.get("/api/tasks", headers={"Authorization": "Bearer nope"}).status_code == 401
        )
    secured.cookies.set("oa_session", "a-session-the-server-does-not-know")
    assert secured.get("/api/tasks").status_code == 401  # an expired or forged session
    secured.cookies.clear()
    assert (
        secured.post("/login", data={"token": "wrong-" + "x" * 30, "next": "/"}).status_code == 401
    )
    assert (
        secured.get("/api/tasks", headers=ADMIN).status_code == 200
    )  # a good token is not counted
    assert secured.post("/login", data={"token": TOKEN, "next": "/"}).status_code == 303
    counted = _refusals(secured)
    assert counted["by_action"] == {"auth.refused": 4, "login.token": 1}
    assert counted["total"] == 5 and counted["last_at"] is not None


def test_the_counter_counts_every_refusal_although_the_table_keeps_only_some(
    secured: TestClient,
) -> None:
    for _ in range(REFUSALS_PER_MINUTE + 10):
        secured.get("/api/tasks", headers={"Authorization": "Bearer nope"})
    assert _refusals(secured)["total"] == REFUSALS_PER_MINUTE + 10


def test_the_counter_of_refusals_is_for_the_operator_only(secured: TestClient) -> None:
    assert secured.get("/api/security-events/refusals").status_code == 401
    token = secured.post(
        "/api/credentials/internal",
        headers=ADMIN,
        json={"type": "api_access_token", "name": "CI_T", "description": ""},
    ).json()["token"]
    managed = {"Authorization": f"Bearer {token}"}
    assert secured.get("/api/security-events/refusals", headers=managed).status_code == 403
