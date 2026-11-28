"""A status value and a label with a colour of the owner's own (ADR-097 / ADR-098 addenda): ``tone`` ``custom`` with ``hex``, validated the same way
over the web API and ``/api/v1``, shown on the cards, and migration 0077 with the guard views installed."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable, Generator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from alembic import command
from openartifact.app import _create_app
from openartifact.config import Settings
from tests.helpers import alembic_config
from tests.test_integration import HEADERS, TOKEN

KINDS = [
    pytest.param("/api/board/states", "states", id="state-web"),
    pytest.param("/api/v1/states", "states", id="state-v1"),
    pytest.param("/api/board/labels", "labels", id="label-web"),
    pytest.param("/api/v1/labels", "labels", id="label-v1"),
]


@pytest.fixture
def client(migrated_settings: Settings) -> Generator[TestClient, None, None]:
    settings = migrated_settings.model_copy(
        update={"api_token": TOKEN, "secret_key": "k" * 40, "card_sweep_interval_seconds": 0}
    )
    with TestClient(_create_app(settings), headers=HEADERS) as c:
        yield c


def _row(reply: Any, key: str, name: str) -> dict[str, Any]:
    return next(x for x in reply.json()[key] if x["name"] == name)


@pytest.mark.parametrize(("url", "key"), KINDS)
def test_a_custom_colour_is_stored_normalised_and_read_back(
    client: TestClient, url: str, key: str
) -> None:
    made = client.post(url, json={"name": "Mine", "tone": "custom", "hex": "#2e7"})
    assert made.status_code == 201, made.text
    row = _row(made, key, "Mine")
    assert (row["tone"], row["hex"]) == ("custom", "#22EE77")
    plain = _row(client.post(url, json={"name": "Plain"}), key, "Plain")
    assert (plain["tone"], plain["hex"]) == ("neutral", None)


@pytest.mark.parametrize(("url", "key"), KINDS)
def test_custom_needs_a_hex_and_a_hex_needs_custom(client: TestClient, url: str, key: str) -> None:
    no_hex = client.post(url, json={"name": "A", "tone": "custom"})
    assert no_hex.status_code == 422 and "needs a hex colour" in no_hex.text
    bad = client.post(url, json={"name": "B", "tone": "custom", "hex": "#12"})
    assert bad.status_code == 422 and "#RGB or #RRGGBB" in bad.text
    stray = client.post(url, json={"name": "C", "tone": "red", "hex": "#2E7D32"})
    assert stray.status_code == 422 and "needs the tone 'custom'" in stray.text
    alone = client.post(url, json={"name": "D", "hex": "#2E7D32"})
    assert alone.status_code == 422 and "needs the tone 'custom'" in alone.text
    unknown = client.post(url, json={"name": "E", "tone": "pink"})
    assert unknown.status_code == 422 and "custom" in unknown.text
    assert client.post(url, json={"name": "F", "tone": "red"}).status_code == 201
    on_plain = client.put(f"{url}/F", json={"hex": "#2E7D32"})
    assert on_plain.status_code == 422 and "needs the tone 'custom'" in on_plain.text
    assert _row(client.get(url), key, "F")["hex"] is None


@pytest.mark.parametrize(("url", "key"), KINDS)
def test_changing_the_tone_and_the_colour(client: TestClient, url: str, key: str) -> None:
    client.post(url, json={"name": "X", "tone": "blue"})
    custom = client.put(f"{url}/X", json={"tone": "custom", "hex": "#C0392B"})
    assert custom.status_code == 200, custom.text
    assert (_row(custom, key, "X")["tone"], _row(custom, key, "X")["hex"]) == ("custom", "#C0392B")
    again = client.put(f"{url}/X", json={"hex": "#112233"})  # recolour while custom
    assert _row(again, key, "X")["hex"] == "#112233"
    back = client.put(f"{url}/X", json={"tone": "green"})  # a tone drops the colour
    assert (_row(back, key, "X")["tone"], _row(back, key, "X")["hex"]) == ("green", None)
    still = client.put(f"{url}/X", json={"tone": "custom"})
    assert still.status_code == 422 and "needs a hex colour" in still.text


def test_a_card_carries_the_colour_of_its_label(client: TestClient) -> None:
    client.post("/api/board/labels", json={"name": "Mine", "tone": "custom", "hex": "#2E7D32"})
    card = client.post("/api/tasks", json={"title": "T", "labels": ["Mine"]}).json()
    shown = client.get(f"/api/tasks/{card['id']}").json()["labels"]
    assert shown[0]["tone"] == "custom" and shown[0]["hex"] == "#2E7D32"


def test_migration_0077_adds_the_columns_with_the_views_installed_keeps_the_tones_and_goes_down(
    at_revision: Callable[[str], Path],
) -> None:
    path = at_revision("0076")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO card_labels (id, name, tone, position) VALUES ('l1', 'Bug', 'red', 0)"
        )
        conn.execute("CREATE VIEW v_guard_artifacts AS SELECT id, status FROM tasks")
    command.upgrade(alembic_config(), "0077")
    with sqlite3.connect(path) as conn:
        for table in ("card_states", "card_labels"):
            assert "colour" in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        assert conn.execute("SELECT tone, colour FROM card_labels").fetchall() == [("red", None)]
        conn.execute("UPDATE card_labels SET tone = 'custom', colour = '#2E7D32'")
    command.downgrade(alembic_config(), "0076")
    with sqlite3.connect(path) as conn:
        for table in ("card_states", "card_labels"):
            assert "colour" not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        assert conn.execute("SELECT tone FROM card_labels").fetchall() == [("neutral",)]
    command.upgrade(alembic_config(), "0077")
