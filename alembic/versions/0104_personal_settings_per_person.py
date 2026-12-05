"""The personal settings belong to the acting person (ADR-131, addendum 17).

Revision ID: 0104
Revises: 0103
Create Date: 2026-12-04

Until now a personal setting was one global row: ``personal.<field>`` for distribution 0 and ``<name>.personal.<field>`` for another
distribution. A setting is kept per person now: ``personal.<person>.<field>`` and ``<name>.personal.<person>.<field>``. The person every
existing row is given to is the default person of distribution 0, ``owner`` (the one operator); a person id has no dot, a field name has none,
so the two shapes cannot be mistaken for each other.

Only rows of the old shape are touched (exactly one segment after ``personal.``); a row that is already per person stays. If the new key is taken
already (the old application wrote the old key again after a downgrade), the old row is the newer one and replaces it.

The downgrade moves the rows of ``owner`` back. It deletes nothing: if another person has settings, it refuses with the list of the persons and
stays at 0104 (a single global setting cannot hold two persons' values).

``app_settings`` is only updated, never rebuilt, so the guard views (``v_guard_*``, made again at every start) are no obstacle.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0104"
down_revision: str | None = "0103"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: The default person of distribution 0 (``openartifact/identity.py``): written here on purpose, a migration never imports the application.
DEFAULT_PERSON = "owner"
_OLD = re.compile(r"^(?P<head>(?:[a-z][a-z0-9-]*\.)?personal\.)(?P<field>[^.]+)$")
_NEW = re.compile(
    r"^(?P<head>(?:[a-z][a-z0-9-]*\.)?personal\.)(?P<person>[^.]+)\.(?P<field>[^.]+)$"
)


def _keys(pattern: str) -> list[str]:
    rows = op.get_bind().execute(
        sa.text("SELECT key FROM app_settings WHERE key LIKE :a OR key LIKE :b"),
        {"a": f"{pattern}%", "b": f"%.{pattern}%"},
    )
    return [row[0] for row in rows]


def _move(old: str, new: str) -> None:
    bind = op.get_bind()
    bind.execute(sa.text("DELETE FROM app_settings WHERE key = :new"), {"new": new})
    bind.execute(
        sa.text("UPDATE app_settings SET key = :new WHERE key = :old"), {"new": new, "old": old}
    )


def upgrade() -> None:
    for key in _keys("personal."):
        match = _OLD.match(key)
        if match:
            _move(key, f"{match['head']}{DEFAULT_PERSON}.{match['field']}")


def downgrade() -> None:
    moves: list[tuple[str, str]] = []
    others: set[str] = set()
    for key in _keys("personal."):
        match = _NEW.match(key)
        if not match:
            continue
        if match["person"] == DEFAULT_PERSON:
            moves.append((key, f"{match['head']}{match['field']}"))
        else:
            others.add(match["person"])
    if others:
        raise RuntimeError(
            "Cannot go back to 0103: personal settings of other persons are stored "
            f"({', '.join(sorted(others))}) and the old shape holds one value per setting. Nothing was deleted. "
            "Remove those settings first, or stay at 0104."
        )
    for old, new in moves:
        _move(old, new)
