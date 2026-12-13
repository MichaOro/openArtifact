"""What the start finds and says (card #295, ADR-101 and ADR-106 addenda): unknown setting names with the application's prefix (with a
"did you mean" when one is close), a directory the application cannot use, and the security warnings of ``Settings`` are collected as
findings; a directory that makes the start impossible stays a clear error with the exit code 2, everything else is a finding that does not
stop the start. Findings are stored, written to the log and the security events, shown until acknowledged, and an unchanged finding does not
come back after a restart. No value of a secret is ever in a finding, only names. Migration 0098 makes the table."""

from __future__ import annotations

import logging
import os
import socket
import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.start_check import problem
from openartifact.startup_findings import Finding, collect, unknown_settings
from tests.helpers import alembic_config

BASE = "/api/startup-findings"
SECRET = "s3cr3t-value-that-must-never-appear-0123456789"
ADMIN_TOKEN = "findings-token-" + "x" * 24
HEADERS = {"Authorization": f"Bearer {ADMIN_TOKEN}"}
GUARD_VIEWS = (
    "v_guard_runs",
    "v_guard_steps",
    "v_guard_tool_calls",
    "v_guard_artifacts",
    "v_guard_lanes",
)
NO_FILE = Path("/nonexistent/openartifact.env")


def _free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def _only_openartifact_names(monkeypatch: pytest.MonkeyPatch) -> None:
    """The names of the machine the tests run on must not matter: no ``OPENARTIFACT_*`` name is left but the ones a test sets."""
    for name in [n for n in os.environ if n.upper().startswith("OPENARTIFACT_")]:
        if name not in ("OPENARTIFACT_DATA_DIR", "OPENARTIFACT_DATABASE_FILENAME"):
            monkeypatch.delenv(name)


@pytest.fixture
def api(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Generator[Callable[[], TestClient], None, None]:
    """Starts the application again on the same database every time it is called (a restart); open mode, so the client is a browser."""
    _only_openartifact_names(monkeypatch)
    monkeypatch.chdir(migrated_settings.data_dir)  # no ``.env`` of the checkout is read
    clients: list[TestClient] = []

    def start() -> TestClient:
        client = TestClient(_create_app(migrated_settings))
        client.__enter__()
        clients.append(client)
        return client

    yield start
    for client in reversed(clients):
        client.__exit__(None, None, None)


def _stop(client: TestClient) -> None:
    client.__exit__(None, None, None)


def _list(client: TestClient, **query: str) -> list[dict[str, Any]]:
    response = client.get(BASE, params=query)
    assert response.status_code == 200, response.text
    return response.json()  # type: ignore[no-any-return]


# ── collecting ─────────────────────────────────────────────────────────


def test_a_typo_in_a_setting_name_is_found_with_a_suggestion() -> None:
    found = unknown_settings(["OPENARTIFACT_API_TOCKEN", "OPENARTIFACT_PORT"])
    assert [f.subject for f in found] == ["OPENARTIFACT_API_TOCKEN"]
    typo = found[0]
    assert (typo.code, typo.severity, typo.suggestion) == (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_API_TOKEN",
    )
    assert typo.message == (
        "OPENARTIFACT_API_TOCKEN is not a setting of OpenArtifact and is ignored. Did you mean OPENARTIFACT_API_TOKEN?"
    )


def test_a_name_without_a_close_match_is_a_notice_without_a_suggestion() -> None:
    found = unknown_settings(["OPENARTIFACT_COMPLETELY_DIFFERENT_THING"])
    assert len(found) == 1
    assert (found[0].severity, found[0].suggestion) == ("notice", None)
    assert "Did you mean" not in found[0].message


def test_the_names_of_the_compose_file_and_the_runner_are_not_findings() -> None:
    names = [
        "OPENARTIFACT_BIND",
        "OPENARTIFACT_PUBLISHED_PORT",
        "OPENARTIFACT_TAG",
        "OPENARTIFACT_AGENT_IMAGE",
        "OPENARTIFACT_AGENT_NETWORK",
        "OPENARTIFACT_AGENT_TOOLS_VOLUME",
        "OPENARTIFACT_RELAY_VOLUME",
        "OPENARTIFACT_DOCKER_SOCKET",
        "OPENARTIFACT_RUNNER_NETWORK",
        "openartifact_log_level",  # the case does not matter, like for the settings
    ]
    assert unknown_settings(names) == []


def test_a_clean_configuration_has_no_finding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_openartifact_names(monkeypatch)
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVEL", "info")
    settings = Settings(data_dir=tmp_path, _env_file=None)  # type: ignore[call-arg]
    assert collect(settings, env_file=NO_FILE) == []


def test_the_environment_and_the_env_file_are_both_read_for_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_openartifact_names(monkeypatch)
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    env_file = tmp_path / ".env"
    env_file.write_text("OPENARTIFACT_PROT=2910\nOPENARTIFACT_HOST=127.0.0.1\nOTHER_THING=1\n")
    settings = Settings(data_dir=tmp_path, _env_file=None)  # type: ignore[call-arg]
    found = {f.subject: f.suggestion for f in collect(settings, env_file=env_file)}
    assert found == {
        "OPENARTIFACT_LOG_LEVLE": "OPENARTIFACT_LOG_LEVEL",
        "OPENARTIFACT_PROT": "OPENARTIFACT_PORT",
    }


def test_the_security_warnings_of_the_settings_are_findings(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_openartifact_names(monkeypatch)
    settings = Settings(  # type: ignore[call-arg]
        data_dir=tmp_path, api_token="a" * 40, secret_key="b" * 40, _env_file=None
    )
    found = collect(settings, env_file=NO_FILE)
    assert [f.code for f in found] == ["security_warning"] * len(settings.security_warnings())
    assert len(found) == 3  # the weak token, the weak key and the empty list of hosts
    assert {f.message for f in found} == set(settings.security_warnings())
    assert {f.subject for f in found} == {
        "OPENARTIFACT_API_TOKEN",
        "OPENARTIFACT_SECRET_KEY",
        "OPENARTIFACT_ALLOWED_HOSTS",
    }
    assert all(f.severity == "warning" for f in found)
    assert "a" * 40 not in " ".join(f.message for f in found)


def test_a_missing_runner_directory_is_a_finding_only_when_code_nodes_are_switched_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_openartifact_names(monkeypatch)
    socket_path = tmp_path / "missing" / "runner.sock"
    off = Settings(data_dir=tmp_path, code_runner_socket=socket_path, _env_file=None)  # type: ignore[call-arg]
    assert collect(off, env_file=NO_FILE) == []
    on = off.model_copy(update={"code_nodes_enabled": True})
    (found,) = collect(on, env_file=NO_FILE)
    assert (found.code, found.severity, found.subject) == (
        "runner_directory",
        "warning",
        str(socket_path.parent),
    )
    assert "OPENARTIFACT_CODE_RUNNER_SOCKET" in found.message
    unsandboxed = on.model_copy(update={"code_runtime": "unsandboxed"})
    assert collect(unsandboxed, env_file=NO_FILE) == []


def test_the_fingerprint_follows_the_wording_not_the_time() -> None:
    first = Finding("unknown_setting", "warning", "OPENARTIFACT_X", "a message")
    same = Finding("unknown_setting", "warning", "OPENARTIFACT_X", "a message")
    other_text = Finding("unknown_setting", "warning", "OPENARTIFACT_X", "another message")
    other_code = Finding("security_warning", "warning", "OPENARTIFACT_X", "a message")
    assert first.fingerprint == same.fingerprint
    assert len({first.fingerprint, other_text.fingerprint, other_code.fingerprint}) == 3
    assert len(first.fingerprint) == 64


# ── what makes the start impossible ────────────────────────────────────


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root may write to any directory, so no mode can lock it out"
)
def test_a_data_directory_that_cannot_be_written_stops_the_start_with_a_sentence(
    tmp_path: Path,
) -> None:
    locked = tmp_path / "data"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        message = problem(Settings(data_dir=locked, port=_free_port(), _env_file=None))  # type: ignore[call-arg]
    finally:
        locked.chmod(0o700)
    assert message == (
        f"The data directory {locked} is not writable for this user. Fix its permissions or set "
        "OPENARTIFACT_DATA_DIR to a directory the application may write to."
    )


@pytest.mark.skipif(
    os.geteuid() == 0, reason="root may write to any directory, so no mode can lock it out"
)
def test_a_data_directory_that_does_not_exist_yet_is_judged_by_the_directory_it_would_be_made_in(
    tmp_path: Path,
) -> None:
    parent = tmp_path / "locked"
    parent.mkdir()
    parent.chmod(0o500)
    try:
        refused = problem(Settings(data_dir=parent / "data", port=_free_port(), _env_file=None))  # type: ignore[call-arg]
    finally:
        parent.chmod(0o700)
    assert (
        refused is not None and f"{parent / 'data'}" in refused and "cannot be created" in refused
    )
    assert (
        problem(Settings(data_dir=tmp_path / "new" / "data", port=_free_port(), _env_file=None))  # type: ignore[call-arg]
        is None
    )


def test_a_data_directory_that_is_a_file_is_said(tmp_path: Path) -> None:
    file = tmp_path / "data"
    file.write_text("x")
    message = problem(Settings(data_dir=file, port=_free_port(), _env_file=None))  # type: ignore[call-arg]
    assert (
        message
        == f"The data directory {file} is not a directory. Set OPENARTIFACT_DATA_DIR to one."
    )


# ── storing, showing, acknowledging ────────────────────────────────────


def test_a_clean_start_stores_and_shows_nothing(api: Callable[[], TestClient]) -> None:
    client = api()
    assert _list(client) == []
    assert _list(client, acknowledged="any") == []


def test_a_typo_is_stored_logged_and_written_to_the_security_events(
    api: Callable[[], TestClient],
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.setenv("OPENARTIFACT_API_TOCKEN", SECRET)
    with caplog.at_level(logging.INFO):
        client = api()
    (found,) = _list(client)
    assert (found["code"], found["severity"], found["subject"], found["suggestion"]) == (
        "unknown_setting",
        "warning",
        "OPENARTIFACT_API_TOCKEN",
        "OPENARTIFACT_API_TOKEN",
    )
    assert found["acknowledged"] is False
    assert found["message"].startswith("OPENARTIFACT_API_TOCKEN is not a setting")
    logged = [
        r
        for r in caplog.records
        if "OPENARTIFACT_API_TOCKEN" in r.getMessage() and r.name != "openartifact.security"
    ]
    assert logged and logged[0].levelno == logging.WARNING
    events = [
        e for e in client.get("/api/security-events").json() if e["action"] == "startup.finding"
    ]
    assert len(events) == 1
    assert (events[0]["target"], events[0]["actor"], events[0]["outcome"]) == (
        "OPENARTIFACT_API_TOCKEN",
        "system",
        "ok",
    )
    assert events[0]["detail"]["code"] == "unknown_setting"
    assert events[0]["detail"]["severity"] == "warning"


def test_no_value_of_a_secret_is_in_a_finding_the_log_or_the_database(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    _only_openartifact_names(monkeypatch)
    monkeypatch.chdir(migrated_settings.data_dir)
    monkeypatch.setenv("OPENARTIFACT_API_TOCKEN", SECRET)
    monkeypatch.setenv("OPENARTIFACT_OIDC_CLIENT_SECRETT", SECRET)
    weak = migrated_settings.model_copy(
        update={"api_token": "q" * 40, "secret_key": "r" * 40, "allowed_hosts": ""}
    )
    with caplog.at_level(logging.DEBUG), TestClient(_create_app(weak)) as client:
        client.headers.update({"Authorization": f"Bearer {'q' * 40}"})
        shown = client.get(BASE, params={"acknowledged": "any"}).json()
        events = client.get("/api/security-events").json()
    assert len(shown) == 2 + 3, [
        s["subject"] for s in shown
    ]  # two typos and three security warnings (the token, the key, the hosts)
    path = weak.data_dir / weak.database_filename
    with sqlite3.connect(path) as db:
        dumped = repr(db.execute("SELECT * FROM startup_findings").fetchall()) + repr(
            db.execute("SELECT * FROM security_events").fetchall()
        )
    everything = (
        repr(shown) + repr(events) + dumped + "\n".join(r.getMessage() for r in caplog.records)
    )
    for value in (SECRET, "q" * 40, "r" * 40):
        assert value not in everything, "a value of a secret got into a finding or its copies"


def test_an_acknowledged_finding_stays_acknowledged_over_a_restart(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    first = api()
    (found,) = _list(first)
    done = first.post(f"{BASE}/acknowledge", json={"ids": [found["id"]]})
    assert (done.status_code, done.json()) == (200, {"acknowledged": 1, "ids": [found["id"]]})
    assert _list(first) == []
    _stop(first)
    second = api()
    assert _list(second) == []  # it is the same finding: it does not come back
    (kept,) = _list(second, acknowledged="true")
    assert kept["id"] == found["id"] and kept["acknowledged"] is True
    events = [
        e for e in second.get("/api/security-events").json() if e["action"] == "startup.finding"
    ]
    assert len(events) == 1, (
        "an unchanged finding is written to the security events once, not at every start"
    )


def test_a_finding_that_is_not_acknowledged_is_shown_again_after_a_restart_and_stored_once(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    first = api()
    (found,) = _list(first)
    _stop(first)
    second = api()
    (again,) = _list(second, acknowledged="any")
    assert again["id"] == found["id"]
    assert again["acknowledged"] is False
    assert again["last_seen_at"] >= found["last_seen_at"]


def test_a_changed_finding_comes_back_even_when_the_old_one_was_acknowledged(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    first = api()
    (old,) = _list(first)
    first.post(f"{BASE}/acknowledge", json={"all": True}).raise_for_status()
    _stop(first)
    monkeypatch.delenv("OPENARTIFACT_LOG_LEVLE")
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLEL", "info")  # another name: another finding
    second = api()
    (new,) = _list(second)
    assert new["id"] != old["id"] and new["subject"] == "OPENARTIFACT_LOG_LEVLEL"
    assert len(_list(second, acknowledged="any")) == 2


def test_a_finding_that_is_gone_is_not_shown_any_more(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    first = api()
    assert len(_list(first)) == 1
    _stop(first)
    monkeypatch.delenv("OPENARTIFACT_LOG_LEVLE")  # the mistake was fixed
    second = api()
    assert _list(second, acknowledged="any") == []


def test_acknowledging_asks_for_ids_or_all_is_idempotent_and_tells_other_tabs(
    api: Callable[[], TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    for name in ("OPENARTIFACT_LOG_LEVLE", "OPENARTIFACT_PROT", "OPENARTIFACT_HSOT"):
        monkeypatch.setenv(name, "x")
    client = api()
    ids = [f["id"] for f in _list(client)]
    assert len(ids) == 3
    assert client.post(f"{BASE}/acknowledge", json={}).status_code == 422
    assert client.post(f"{BASE}/acknowledge", json={"ids": ids[:1], "all": True}).status_code == 422
    one = client.post(f"{BASE}/acknowledge", json={"ids": ids[:1]})
    assert one.json() == {"acknowledged": 1, "ids": ids[:1]}
    again = client.post(f"{BASE}/acknowledge", json={"ids": ids[:1]})
    assert again.json() == {"acknowledged": 0, "ids": []}
    unknown = client.post(f"{BASE}/acknowledge", json={"ids": ["no-such-id"]})
    assert unknown.json() == {"acknowledged": 0, "ids": []}
    rest = client.post(f"{BASE}/acknowledge", json={"all": True})
    assert rest.json()["acknowledged"] == 2 and set(rest.json()["ids"]) == set(ids[1:])
    assert _list(client) == []


def test_the_list_refuses_a_value_it_does_not_know(api: Callable[[], TestClient]) -> None:
    client = api()
    assert client.get(BASE, params={"acknowledged": "maybe"}).status_code == 422


def test_only_the_browser_acknowledges_not_a_token_and_not_the_integration_api_or_mcp(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    _only_openartifact_names(monkeypatch)
    monkeypatch.chdir(migrated_settings.data_dir)
    monkeypatch.setenv("OPENARTIFACT_LOG_LEVLE", "info")
    settings = migrated_settings.model_copy(
        update={"api_token": ADMIN_TOKEN, "secret_key": "k" * 40, "allowed_hosts": "testserver"}
    )
    with TestClient(_create_app(settings)) as client:
        listed = client.get(BASE, headers=HEADERS, params={"acknowledged": "any"})
        assert listed.status_code == 200, listed.text
        (found,) = [f for f in listed.json() if f["subject"] == "OPENARTIFACT_LOG_LEVLE"]
        refused = client.post(f"{BASE}/acknowledge", headers=HEADERS, json={"all": True})
        assert (refused.status_code, refused.json()["detail"]) == (
            403,
            "Startup findings are acknowledged from the application window only.",
        )
        signed_in = client.post(
            "/login", data={"token": ADMIN_TOKEN, "next": "/"}, follow_redirects=False
        )
        assert signed_in.status_code == 303 and "oa_session" in client.cookies
        assert [
            f["acknowledged"] for f in _list(client, acknowledged="any") if f["id"] == found["id"]
        ] == [False]
        done = client.post(f"{BASE}/acknowledge", json={"ids": [found["id"]]})
        assert done.status_code == 200 and done.json()["acknowledged"] == 1
        schema = client.get("/openapi.json", headers=HEADERS).json()
        assert [p for p in schema["paths"] if p.startswith("/api/startup-findings")]
        assert not [p for p in schema["paths"] if p.startswith("/api/v1/") and "finding" in p]
        assert client.get("/api/v1/startup-findings", headers=HEADERS).status_code == 404


def test_acknowledged_findings_are_kept_to_a_limit(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    from openartifact.startup_findings_service import KEEP_ACKNOWLEDGED

    _only_openartifact_names(monkeypatch)
    monkeypatch.chdir(migrated_settings.data_dir)
    for index in range(KEEP_ACKNOWLEDGED + 3):
        monkeypatch.setenv(f"OPENARTIFACT_NOSUCHTHING_{index:04d}", "1")
    with TestClient(_create_app(migrated_settings)) as client:
        client.post(f"{BASE}/acknowledge", json={"all": True}).raise_for_status()
    with TestClient(_create_app(migrated_settings)) as client:
        assert len(_list(client, acknowledged="true")) == KEEP_ACKNOWLEDGED


# ── migration 0098 ──────────────────────────────────────────────────────


def test_migration_0098_makes_the_table_with_the_views_installed_and_goes_down(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0097")
    with sqlite3.connect(path) as conn:
        views = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")}
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'startup_findings'"
        ).fetchall()
    assert views <= set(GUARD_VIEWS)
    command.upgrade(alembic_config(), "0098")
    with sqlite3.connect(path) as conn:
        columns = {r[1] for r in conn.execute("PRAGMA table_info(startup_findings)")}
        indexes = {r[1]: r[2] for r in conn.execute("PRAGMA index_list(startup_findings)")}
        now_views = {
            r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'view'")
        }
        conn.execute(
            "INSERT INTO startup_findings (id, fingerprint, code, severity, subject, message, first_seen_at, last_seen_at) "
            "VALUES ('f1', 'abc', 'unknown_setting', 'warning', 'S', 'M', '2026-12-02 10:00:00', '2026-12-02 10:00:00')"
        )
        with pytest.raises(sqlite3.IntegrityError, match="UNIQUE constraint failed"):
            conn.execute(
                "INSERT INTO startup_findings (id, fingerprint, code, severity, subject, message, first_seen_at, last_seen_at) "
                "VALUES ('f2', 'abc', 'unknown_setting', 'warning', 'S', 'M', '2026-12-02 10:00:00', '2026-12-02 10:00:00')"
            )
    assert {
        "id", "fingerprint", "code", "severity", "subject", "suggestion", "message",
        "first_seen_at", "last_seen_at", "acknowledged_at",
    } == columns  # fmt: skip
    assert 1 in indexes.values(), "the fingerprint is unique"
    assert now_views == views, "a migration that only creates leaves the guard views alone"
    command.downgrade(alembic_config(), "0097")
    with sqlite3.connect(path) as conn:
        assert not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'startup_findings'"
        ).fetchall()
    command.upgrade(alembic_config(), "0098")
