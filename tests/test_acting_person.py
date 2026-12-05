"""The acting person (ADR-131, add. 17): distribution 0 resolves it itself (``identity.py``), the personal settings belong to the person it
names, and migration 0104 moves the old rows to the default person."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact import identity
from openartifact.app import _create_app
from openartifact.config import Settings
from openartifact.engine.guard_views import install as install_guard_views
from openartifact.identity import OPERATOR, ActingPerson, Evidence
from openartifact.settings_keys import SettingsKeyError, personal_key
from openartifact_core import Distribution
from tests.helpers import alembic_config

URL = "/api/settings/personal"


def by_header(evidence: Evidence) -> ActingPerson | None:
    """A resolver of a test distribution: the person is named by a header (a stand-in for a sign-in of its own)."""
    name = evidence.headers.get("x-person")
    return ActingPerson(name, name.capitalize()) if name else None


def replacing(monkeypatch: pytest.MonkeyPatch, resolver: Any) -> None:
    """Test-internal: stand in for the module-level resolver (it is no slot of the registry)."""
    monkeypatch.setattr(identity, "default_resolver", resolver)


@pytest.fixture
def start(
    migrated_settings: Settings, monkeypatch: pytest.MonkeyPatch
) -> Iterator[Callable[..., TestClient]]:
    started: list[TestClient] = []

    def make(*extra: Distribution, settings: Settings | None = None) -> TestClient:
        monkeypatch.setattr("openartifact.distribution.discover", lambda group: list(extra))
        client = TestClient(_create_app(settings or migrated_settings))
        client.__enter__()
        started.append(client)
        return client

    yield make
    for client in reversed(started):
        client.__exit__(None, None, None)


def rows(settings: Settings) -> dict[str, str]:
    with sqlite3.connect(settings.data_dir / settings.database_filename) as conn:
        return dict(
            conn.execute("SELECT key, value FROM app_settings WHERE key LIKE '%personal.%'")
        )


# ── the person and the default resolver ───────────────────────────────


def test_the_default_resolver_names_the_one_operator_for_every_way_in_that_is_a_person() -> None:
    assert ActingPerson("owner", "Owner") == OPERATOR
    for access in ("admin", "session", "open"):
        assert identity.default_resolver(Evidence(access)) == OPERATOR
    # what is no person stays what it is: an integration or an agent does not become the operator
    assert identity.default_resolver(Evidence("managed", token_name="ci")) is None
    assert identity.default_resolver(Evidence(None)) is None


@pytest.mark.parametrize("bad", ["", "Owner", "a.b", "a b", "x" * 25, "-a", "a/b"])
def test_the_id_of_a_person_becomes_part_of_a_key_so_it_is_plain(bad: str) -> None:
    with pytest.raises(ValueError, match="no id of a person"):
        ActingPerson(bad, "Name")
    with pytest.raises(SettingsKeyError, match="no id of a person"):
        personal_key("openartifact", "theme", bad)


def test_the_single_user_is_the_operator(
    migrated_settings: Settings, start: Callable[..., TestClient]
) -> None:
    client = start()
    client.put(URL, json={"board_view": "grouped"}).raise_for_status()
    assert client.get(URL).json()["board_view"] == "grouped"
    assert set(rows(migrated_settings)) == {"personal.owner.board_view"}


def test_the_session_and_the_token_of_the_single_user_act_as_the_operator(
    migrated_settings: Settings, start: Callable[..., TestClient]
) -> None:
    settings = migrated_settings.model_copy(update={"api_token": "t" * 40, "secret_key": "s" * 40})
    client = start(settings=settings)
    client.headers["Authorization"] = "Bearer " + "t" * 40
    client.put(URL, json={"board_view": "grouped"}).raise_for_status()
    assert rows(migrated_settings) == {"personal.owner.board_view": '"grouped"'}
    assert client.get(URL).json()["board_view"] == "grouped"


# ── other persons through a stand-in of the resolver (storage layer) ──


def test_two_persons_have_separate_settings_and_the_engine_keeps_the_operators(
    migrated_settings: Settings, start: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    replacing(monkeypatch, by_header)
    client = start()
    ann, bob = {"x-person": "ann"}, {"x-person": "bob"}
    client.put(
        URL, json={"board_view": "grouped", "max_parallel_executions": 2}, headers=ann
    ).raise_for_status()
    assert client.get(URL, headers=bob).json()["board_view"] == "classic"
    client.put(
        URL, json={"board_view": "grouped", "max_parallel_executions": 7}, headers=bob
    ).raise_for_status()
    client.put(URL, json={"board_view": "classic"}, headers=bob).raise_for_status()
    assert client.get(URL, headers=ann).json()["board_view"] == "grouped"
    assert client.get(URL, headers=bob).json()["board_view"] == "classic"
    assert {k for k in rows(migrated_settings)} == {
        "personal.ann.board_view",
        "personal.ann.max_parallel_executions",
        "personal.bob.board_view",
        "personal.bob.max_parallel_executions",
    }
    # the engine reads the operator's settings: neither ann nor bob moved its limit
    assert client.app.state.engine._slots.parallel_limit is None  # type: ignore[attr-defined]


def test_a_request_without_a_person_may_read_but_not_write_personal_settings(
    start: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    replacing(monkeypatch, by_header)
    client = start()
    assert client.get(URL).status_code == 200  # the operator's, as for an integration today
    refused = client.put(URL, json={"board_view": "grouped"})
    assert refused.status_code == 403
    assert "No person acts" in refused.json()["detail"]
    assert client.get(URL).json()["board_view"] == "classic"


@pytest.mark.parametrize(
    "resolver",
    [
        lambda evidence: 1 / 0,
        lambda evidence: "owner",
        lambda evidence: {"id": "owner"},
    ],
    ids=["raises", "text", "mapping"],
)
def test_a_resolver_that_fails_or_answers_no_person_leaves_the_request_without_one(
    start: Callable[..., TestClient],
    resolver: Callable[[Evidence], Any],
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    replacing(monkeypatch, resolver)
    client = start()
    assert client.put(URL, json={"board_view": "grouped"}).status_code == 403
    assert client.get("/health").status_code == 200  # nothing else depends on it
    assert "identity resolver" in caplog.text


def test_an_async_resolver_works(
    start: Callable[..., TestClient], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def resolver(evidence: Evidence) -> ActingPerson | None:
        return ActingPerson("zed", "Zed")

    replacing(monkeypatch, resolver)
    client = start()
    client.put(URL, json={"board_view": "grouped"}).raise_for_status()
    assert client.get(URL).json()["board_view"] == "grouped"


# ── migration 0104 ────────────────────────────────────────────────────

OLD = {
    "personal.board_view": '"grouped"',
    "personal.max_parallel_executions": "3",
    "notes.personal.theme": '"dark"',
    "run.max_steps": "9",
    "cards.rules": "{}",
}
NEW = {
    "personal.owner.board_view": '"grouped"',
    "personal.owner.max_parallel_executions": "3",
    "notes.personal.owner.theme": '"dark"',
    "run.max_steps": "9",
    "cards.rules": "{}",
}


def _put(db: Path, values: dict[str, str]) -> None:
    with sqlite3.connect(db) as conn:
        for key, value in values.items():
            conn.execute(
                "INSERT INTO app_settings (key, value, updated_at) VALUES (?, ?, CURRENT_TIMESTAMP)",
                (key, value),
            )


def _all(db: Path) -> dict[str, str]:
    with sqlite3.connect(db) as conn:
        return dict(conn.execute("SELECT key, value FROM app_settings"))


def test_migration_0104_moves_the_rows_to_the_default_person_and_back(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0103")
    install_guard_views(db)
    with sqlite3.connect(db) as conn:
        assert (
            conn.execute("SELECT count(*) FROM sqlite_master WHERE type='view'").fetchone()[0] > 0
        )
    _put(db, OLD)
    command.upgrade(alembic_config(), "0104")
    assert _all(db) == NEW
    command.upgrade(alembic_config(), "head")  # idempotent: nothing is moved twice
    assert _all(db) == NEW
    command.downgrade(alembic_config(), "0103")
    assert _all(db) == OLD
    command.upgrade(alembic_config(), "head")
    assert _all(db) == NEW


def test_migration_0104_prefers_the_row_the_old_application_wrote_last(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0103")
    _put(db, {"personal.board_view": '"grouped"', "personal.owner.board_view": '"classic"'})
    command.upgrade(alembic_config(), "0104")
    assert _all(db) == {"personal.owner.board_view": '"grouped"'}


def test_the_downgrade_refuses_while_another_person_has_settings(
    at_revision: Callable[[str], Path],
) -> None:
    db = at_revision("0104")
    _put(db, {"personal.owner.board_view": '"grouped"', "personal.ann.board_view": '"grouped"'})
    with pytest.raises(RuntimeError, match=r"other persons.*\(ann\).*Nothing was deleted"):
        command.downgrade(alembic_config(), "0103")
    with sqlite3.connect(db) as conn:
        assert conn.execute("SELECT version_num FROM alembic_version").fetchall() == [("0104",)]
    assert set(_all(db)) == {"personal.owner.board_view", "personal.ann.board_view"}


def test_the_api_answers_the_values_that_were_stored_before_the_migration(
    at_revision: Callable[[str], Path],
    migrated_settings: Settings,
    start: Callable[..., TestClient],
) -> None:
    db = at_revision("0103")
    _put(db, {"personal.board_view": '"grouped"', "personal.decimal_separator": '","'})
    command.upgrade(alembic_config(), "head")
    client = start()
    answer = client.get(URL).json()
    assert (answer["board_view"], answer["decimal_separator"]) == ("grouped", ",")
