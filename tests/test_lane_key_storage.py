"""A lane's key is its id (migration 0096, card #263 stage 2): the old keys (``done``, ``done_2``) are rewritten to the lanes' uuids everywhere
they were stored, with the guard views installed, and no card loses its lane."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable
from pathlib import Path

from alembic import command
from openartifact.engine import guard_views
from openartifact.guards import versions
from tests.helpers import alembic_config

OLD_KEYS = ("backlog", "in_progress", "done", "done_2")


def _definition(items: list[dict[str, object]]) -> dict[str, object]:
    return {"type": "group", "mode": "all", "items": items}


def _condition(field: str, op: str, value: object) -> dict[str, object]:
    return {"type": "condition", "field": field, "op": op, "value": value}


def _seeded(at_revision: Callable[[str], Path]) -> tuple[Path, dict[str, str]]:
    """A database at 0095 with guard views, four lanes (one made later, as ``done_2``), cards in each, an archived one, a card rule
    and a guard that name lanes by their keys. Returns its path and the uuid of each key."""
    path = at_revision("0095")
    guard_views.install(path)
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO lanes (key, title, position, uuid) VALUES ('done_2', 'DONE', 3, 'dddddddd-0000-4000-8000-000000000002')"
        )
        conn.execute("UPDATE lanes SET title = 'MVP' WHERE key = 'done'")
        ids = dict(conn.execute("SELECT key, uuid FROM lanes").fetchall())
        cards = [("b1", "backlog", None), ("b2", "backlog", None), ("p1", "in_progress", None),
                 ("m1", "done", None), ("d1", "done_2", None), ("d2", "done_2", None),
                 ("d3", "done_2", "done_2"), ("d4", "done_2", "in_progress")]  # fmt: skip
        for number, (card, lane, archived_from) in enumerate(cards, start=1):
            conn.execute(
                "INSERT INTO tasks (id, title, status, position, number, archived_at, archived_from_status) "
                "VALUES (?, ?, ?, 1, ?, ?, ?)",
                (
                    card,
                    card,
                    lane,
                    number,
                    "2026-12-01 10:00:00" if archived_from else None,
                    archived_from,
                ),
            )
        rules = {
            "lanes": {"done_2": [{"when": _definition([]), "actions": [{"action": "set_done", "params": {}}]}]},
            "board": [
                {"when": _definition([_condition("lane", "is", "done"), _condition("lane", "is", ids["in_progress"])]), "actions": []},
                {"when": _definition([_condition("lane", "is", ["backlog", ids["done_2"]])]), "actions": []},
            ],
        }  # fmt: skip
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('cards.rules', ?, CURRENT_TIMESTAMP)",
            (json.dumps(rules),),
        )
        conn.execute(
            "INSERT INTO app_settings (key, value, updated_at) VALUES ('cards.rules.log', ?, CURRENT_TIMESTAMP)",
            (json.dumps([{"number": 9, "title": "t", "lane": "done_2", "rule": "r", "at": "x"}]),),
        )
        when = _definition(
            [
                _condition("lane.done", "equals", 0),
                _definition([_condition("lane.done_2", "at_least", 3), _condition("elapsed", "at_least", 60)]),
                _condition("lane.gone", "equals", 0),
            ]
        )  # fmt: skip
        content = {"name": "g", "when": when, "trigger": {"type": "event", "events": ["enter"]}}
        conn.execute(
            "INSERT INTO guard_definitions (id, name, condition, created_at, updated_at) VALUES ('g1', 'g', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (json.dumps(when),),
        )
        conn.execute(
            "INSERT INTO guard_versions (id, guard_id, number, content, fingerprint, published_via, published_at) "
            "VALUES ('v1', 'g1', 1, ?, ?, 'user', '2026-12-01 10:00:00')",
            (versions.dump(content), versions.fingerprint(content)),
        )
        conn.execute(
            "INSERT INTO guard_definitions (id, name, condition, created_at, updated_at) VALUES ('g2', 'other', ?, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            (json.dumps(_definition([_condition("elapsed", "at_least", 5)])),),
        )
    return path, ids


def _by_lane(conn: sqlite3.Connection, keys: list[str], column: str = "status") -> list[int]:
    """The number of cards per lane, in the order of ``keys`` (what the lanes are called in the column: the old keys, or the ids)."""
    counts = dict(
        conn.execute(
            f"SELECT {column}, count(*) FROM tasks WHERE {column} IS NOT NULL GROUP BY 1"
        ).fetchall()
    )
    return [counts.get(key, 0) for key in keys]


def test_migration_0096_makes_every_key_the_lane_id_and_every_card_keeps_its_lane(
    at_revision: Callable[[str], Path],
) -> None:
    path, ids = _seeded(at_revision)
    with sqlite3.connect(path) as conn:
        before = _by_lane(conn, list(ids))
        before_archived = _by_lane(conn, list(ids), "archived_from_status")
        titles = dict(conn.execute("SELECT key, title FROM lanes").fetchall())
        assert before == [2, 1, 1, 4] and before_archived == [0, 1, 0, 1]
        assert (
            conn.execute("SELECT count(*) FROM sqlite_master WHERE type = 'view'").fetchone()[0]
            >= 5
        ), "the test has the guard views installed"
    command.upgrade(alembic_config(), "0096")
    guard_views.install(path)
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT key = uuid FROM lanes").fetchall() == [(1,)] * 4
        assert dict(conn.execute("SELECT uuid, title FROM lanes").fetchall()) == {
            ids[k]: t for k, t in titles.items()
        }, "no lane changed or was lost"
        new = list(ids.values())
        assert _by_lane(conn, new) == before, "the same number of cards in every lane"
        assert _by_lane(conn, new, "archived_from_status") == before_archived, (
            "an archived card remembers the same lane"
        )
        assert conn.execute(
            "SELECT count(*) FROM tasks WHERE status NOT IN (SELECT key FROM lanes)"
        ).fetchone() == (0,)
        assert conn.execute(
            "SELECT count(*) FROM tasks WHERE archived_at IS NOT NULL"
        ).fetchone() == (2,)
        assert dict(conn.execute("SELECT id, status FROM tasks").fetchall())["d3"] == ids["done_2"]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        # the views the guard actions read, made again over the new keys: the lane of a card is its lane's key
        assert conn.execute(
            "SELECT count(*) FROM v_guard_artifacts a JOIN v_guard_lanes l ON l.id = a.lane"
        ).fetchone() == (8,)
    command.upgrade(alembic_config(), "head")


def test_migration_0096_rewrites_the_card_rules_the_log_and_the_guards_to_the_ids(
    at_revision: Callable[[str], Path],
) -> None:
    path, ids = _seeded(at_revision)
    with sqlite3.connect(path) as conn:
        draft_before = conn.execute(
            "SELECT condition FROM guard_definitions WHERE id = 'g2'"
        ).fetchone()
    command.upgrade(alembic_config(), "0096")
    with sqlite3.connect(path) as conn:
        rules = json.loads(
            conn.execute("SELECT value FROM app_settings WHERE key = 'cards.rules'").fetchone()[0]
        )
        assert list(rules["lanes"]) == [ids["done_2"]], "the rules of a lane are kept under its id"
        first, second = (rule["when"]["items"] for rule in rules["board"])
        assert [c["value"] for c in first] == [ids["done"], ids["in_progress"]], (
            "a key becomes the id, an id stays"
        )
        assert second[0]["value"] == [ids["backlog"], ids["done_2"]]
        log = json.loads(
            conn.execute("SELECT value FROM app_settings WHERE key = 'cards.rules.log'").fetchone()[
                0
            ]
        )
        assert log[0]["lane"] == "DONE", "the log shows the lane as the name"
        draft = json.loads(
            conn.execute("SELECT condition FROM guard_definitions WHERE id = 'g1'").fetchone()[0]
        )
        inner = draft["items"][1]["items"]
        assert [draft["items"][0]["field"], inner[0]["field"], inner[1]["field"], draft["items"][2]["field"]] == [
            f"lane.{ids['done']}", f"lane.{ids['done_2']}", "elapsed", "lane.gone",
        ], "a lane named by its key is named by its id, in groups too; a lane that is not there is left alone"  # fmt: skip
        content, fingerprint = conn.execute(
            "SELECT content, fingerprint FROM guard_versions WHERE id = 'v1'"
        ).fetchone()
        assert json.loads(content)["when"] == draft, (
            "the published version says the same as the draft"
        )
        assert fingerprint == versions.fingerprint(json.loads(content)), (
            "and its fingerprint is the one of its new content"
        )
        assert (
            conn.execute("SELECT condition FROM guard_definitions WHERE id = 'g2'").fetchone()
            == draft_before
        ), "a guard that names no lane is not touched"


def test_migration_0096_is_the_same_on_a_second_run_and_its_downgrade_leaves_the_data(
    at_revision: Callable[[str], Path],
) -> None:
    path, ids = _seeded(at_revision)
    command.upgrade(alembic_config(), "0096")
    with sqlite3.connect(path) as conn:
        after = conn.execute(
            "SELECT id, status, archived_from_status FROM tasks ORDER BY id"
        ).fetchall()
        lanes = conn.execute("SELECT key, uuid, title FROM lanes ORDER BY key").fetchall()
    command.downgrade(alembic_config(), "0095")
    with sqlite3.connect(path) as conn:
        assert (
            conn.execute(
                "SELECT id, status, archived_from_status FROM tasks ORDER BY id"
            ).fetchall()
            == after
        )
        assert (
            conn.execute("SELECT key, uuid, title FROM lanes ORDER BY key").fetchall() == lanes
        ), "the downgrade does not bring the keys back: they were not kept"
    command.upgrade(alembic_config(), "0096")
    with sqlite3.connect(path) as conn:
        assert (
            conn.execute(
                "SELECT id, status, archived_from_status FROM tasks ORDER BY id"
            ).fetchall()
            == after
        )
        assert all(status in ids.values() for _, status, _ in after)


def test_a_fresh_database_has_the_first_lanes_keyed_by_their_ids(
    at_revision: Callable[[str], Path],
) -> None:
    with sqlite3.connect(at_revision("head")) as conn:
        rows = conn.execute("SELECT key, uuid FROM lanes").fetchall()
    assert len(rows) == 3 and all(key == uuid and len(key) == 36 for key, uuid in rows)
