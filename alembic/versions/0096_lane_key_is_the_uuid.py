"""A lane's key is its id: ``lanes.key`` holds the uuid and every stored copy of the old key is rewritten to it (card #263, stage 2, ADR-090).

Revision ID: 0096
Revises: 0095
Create Date: 2026-12-01

The key of a lane (``done``, ``done_2``) was made once from the first title and says nothing after a rename. It stays the primary key that
``tasks.status`` points at (a column cannot be dropped or retyped here without rebuilding ``tasks``, which the guard views forbid), but it
**is** the lane's id now: ``lanes.key := lanes.uuid``. Everything that stored a key is rewritten to that id in this one migration:

* ``tasks.status`` and ``tasks.archived_from_status`` (a lane that is gone stays as it was);
* ``app_settings`` ``cards.rules``: the rules per lane (``lanes`` is keyed by the lane) and the values of every condition ``lane is`` (a
  key becomes the id, an id stays), and ``cards.rules.log`` (the lane of a deleted card becomes its title, as the log shows it);
* ``guard_definitions.condition`` and ``guard_versions.content`` (with the ``fingerprint`` that hashes it, so a draft and its published version
  stay equal): the fact ``lane.<key>`` becomes ``lane.<id>``.

Only ``UPDATE``: no table is rebuilt and the guard views (``v_guard_*``) are not touched (they are made again at every start). Foreign keys
are not enforced while migrations run (``env.py``); the check at the end says that every card still has its lane.

The frozen snapshots of past executions (``executions.snapshot``) keep the key a guard named; they are history, and a run that is
still going when the application restarts is interrupted.

Downgrade: **no change to the data.** The old keys are not kept (a column of them would be what this migration removes), so they cannot be
made again; a lane keyed by its id works the same for the older code, and the three first lanes get no slug back. Accepted before the MVP.
"""

import hashlib
import json
import uuid
from collections.abc import Callable, Sequence
from typing import Any

import sqlalchemy as sa

from alembic import op

revision: str = "0096"
down_revision: str | None = "0095"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

RULES = "cards.rules"
LOG = "cards.rules.log"
LANE_FACT = "lane."


def _walk(node: Any, visit: Callable[[dict[str, Any]], None]) -> None:
    """Every object inside a parsed JSON value (the conditions are objects with ``field``)."""
    if isinstance(node, dict):
        visit(node)
        for value in node.values():
            _walk(value, visit)
    elif isinstance(node, list):
        for value in node:
            _walk(value, visit)


def _json(text: str | None) -> Any:
    try:
        return json.loads(text or "")
    except ValueError:
        return None


def upgrade() -> None:
    bind = op.get_bind()
    bind.execute(sa.text("PRAGMA defer_foreign_keys = ON"))
    for (key,) in bind.execute(sa.text("SELECT key FROM lanes WHERE uuid = ''")).fetchall():
        bind.execute(
            sa.text("UPDATE lanes SET uuid = :uuid WHERE key = :key"),
            {"uuid": str(uuid.uuid4()), "key": key},
        )
    lanes = bind.execute(sa.text("SELECT key, uuid, title FROM lanes")).fetchall()
    ids = {key: id_ for key, id_, _ in lanes}
    titles = {key: title for key, _, title in lanes}
    homeless = bind.execute(
        sa.text("SELECT count(*) FROM tasks WHERE status NOT IN (SELECT key FROM lanes)")
    ).scalar_one()

    # the cards first (a lane is looked up by its old key), then the lanes
    for column in ("status", "archived_from_status"):
        bind.execute(
            sa.text(
                f"UPDATE tasks SET {column} = (SELECT uuid FROM lanes WHERE lanes.key = tasks.{column}) "
                f"WHERE {column} IN (SELECT key FROM lanes)"
            )
        )
    bind.execute(sa.text("UPDATE lanes SET key = uuid"))

    _card_rules(ids, titles)
    _guards(ids)

    left = bind.execute(
        sa.text("SELECT count(*) FROM tasks WHERE status NOT IN (SELECT key FROM lanes)")
    ).scalar_one()
    if left != homeless:
        raise RuntimeError(f"{left - homeless} cards lost their lane in the migration")


def _card_rules(ids: dict[str, str], titles: dict[str, str]) -> None:
    bind = op.get_bind()
    row = bind.execute(
        sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": RULES}
    ).first()
    stored = _json(row[0]) if row else None
    if isinstance(stored, dict):
        if isinstance(stored.get("lanes"), dict):
            stored["lanes"] = {
                ids.get(lane, lane): found for lane, found in stored["lanes"].items()
            }

        def condition(item: dict[str, Any]) -> None:
            if item.get("field") != "lane":
                return
            value = item.get("value")
            if isinstance(value, list):
                item["value"] = [ids.get(v, v) if isinstance(v, str) else v for v in value]
            elif isinstance(value, str):
                item["value"] = ids.get(value, value)

        _walk(stored, condition)
        bind.execute(
            sa.text("UPDATE app_settings SET value = :v WHERE key = :k"),
            {"v": json.dumps(stored), "k": RULES},
        )
    row = bind.execute(sa.text("SELECT value FROM app_settings WHERE key = :k"), {"k": LOG}).first()
    entries = _json(row[0]) if row else None
    if isinstance(entries, list):
        for entry in entries:
            if isinstance(entry, dict) and entry.get("lane") in titles:
                entry["lane"] = titles[entry["lane"]]
        bind.execute(
            sa.text("UPDATE app_settings SET value = :v WHERE key = :k"),
            {"v": json.dumps(entries), "k": LOG},
        )


def _guards(ids: dict[str, str]) -> None:
    bind = op.get_bind()

    def rewrite(parsed: Any) -> bool:
        changed = False

        def condition(item: dict[str, Any]) -> None:
            nonlocal changed
            field = item.get("field")
            if isinstance(field, str) and field.startswith(LANE_FACT):
                id_ = ids.get(field[len(LANE_FACT) :])
                if id_ is not None:
                    item["field"] = LANE_FACT + id_
                    changed = True

        _walk(parsed, condition)
        return changed

    for guard_id, text in bind.execute(
        sa.text("SELECT id, condition FROM guard_definitions WHERE condition LIKE '%lane.%'")
    ).fetchall():
        parsed = _json(text)
        if parsed is not None and rewrite(parsed):
            bind.execute(
                sa.text("UPDATE guard_definitions SET condition = :v WHERE id = :id"),
                {"v": json.dumps(parsed), "id": guard_id},
            )
    for version_id, text in bind.execute(
        sa.text("SELECT id, content FROM guard_versions WHERE content LIKE '%lane.%'")
    ).fetchall():
        parsed = _json(text)
        if parsed is not None and rewrite(parsed):
            # what ``guards.versions.dump`` makes, so the fingerprint is the one the application computes for the same content
            content = json.dumps(parsed, sort_keys=True, default=str)
            bind.execute(
                sa.text("UPDATE guard_versions SET content = :c, fingerprint = :f WHERE id = :id"),
                {"c": content, "f": hashlib.sha256(content.encode()).hexdigest(), "id": version_id},
            )


def downgrade() -> None:
    """The data stays as it is: the old keys were not kept (see the module text)."""
