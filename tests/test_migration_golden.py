"""The database of distribution 0 is what it was before its migrations went through the core (ADR-131, addendum 8).

Three things are pinned: the schema after ``upgrade head`` on an empty database (every table, index, view and trigger of
``sqlite_master`` with its SQL normalised, in a fixed order), the content of ``alembic_version``, and that a start against a database
that is already at head writes nothing (the bytes and the modification time of the file stay). Each is checked for every way the
chain is run: the Alembic command (``alembic upgrade head``) and the runner of the core. ``tests/fixtures/migration_schema_golden.json``
changes only with a new revision, in the same commit (``python -m tests.test_migration_golden`` writes it)."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from alembic import command
from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.migrations import CONFIG_FILE
from openartifact_core import upgrade_all
from tests.helpers import alembic_config

GOLDEN = Path(__file__).parent / "fixtures" / "migration_schema_golden.json"


_CONSTRAINT = ("CONSTRAINT", "FOREIGN KEY", "PRIMARY KEY", "UNIQUE", "CHECK")


def _clauses(body: str) -> list[str]:
    """The clauses of a ``CREATE TABLE`` body, split at the commas outside parentheses."""
    parts: list[str] = []
    depth = 0
    start = 0
    for position, char in enumerate(body):
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif char == "," and depth == 0:
            parts.append(body[start:position].strip())
            start = position + 1
    parts.append(body[start:].strip())
    return parts


def _normal(sql: str | None) -> str:
    """The SQL of an object with every run of white space as one blank. In a table the columns keep their order and the table
    constraints are sorted: SQLite writes the foreign keys of a rebuilt table in an order that changes from run to run, and
    the order of the constraints means nothing."""
    text = re.sub(r"\s+", " ", sql or "").strip()
    if not text.upper().startswith("CREATE TABLE") or "(" not in text:
        return text
    head, _, rest = text.partition("(")
    body = rest[: rest.rindex(")")]
    clauses = _clauses(body)
    columns = [c for c in clauses if not c.upper().startswith(_CONSTRAINT)]
    constraints = sorted(c for c in clauses if c.upper().startswith(_CONSTRAINT))
    return f"{head}({', '.join(columns + constraints)})"


def schema_of(path: Path) -> dict[str, Any]:
    """The schema of a database file: ``sqlite_master`` (type, name, table, normalised SQL) sorted, and the content of ``alembic_version``."""
    with sqlite3.connect(path) as conn:
        objects = sorted(
            (type_, name, table, _normal(sql))
            for type_, name, table, sql in conn.execute(
                "SELECT type, name, tbl_name, sql FROM sqlite_master"
            )
        )
        version = [tuple(row) for row in conn.execute("SELECT * FROM alembic_version")]
    return {
        "objects": [list(o) for o in objects],
        "alembic_version": [list(v) for v in version],
    }


def _digest(schema: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(schema, sort_keys=True).encode()).hexdigest()


def _upgrade_with_alembic() -> None:
    command.upgrade(alembic_config(), "head")


#: The ways to run the chain of distribution 0 to head; they all have to give the same database.
def _upgrade_with_the_runner() -> None:
    upgrade_all(build_core(), config_file=CONFIG_FILE)


RUNNERS: dict[str, Callable[[], None]] = {
    "alembic": _upgrade_with_alembic,
    "runner": _upgrade_with_the_runner,
}


def _golden() -> dict[str, Any]:
    return json.loads(GOLDEN.read_text())  # type: ignore[no-any-return]


@pytest.mark.parametrize("runner", RUNNERS)
def test_schema_after_upgrade_on_an_empty_database(
    unmigrated_settings: Settings, runner: str
) -> None:
    RUNNERS[runner]()
    schema = schema_of(unmigrated_settings.data_dir / unmigrated_settings.database_filename)
    golden = _golden()
    assert schema["alembic_version"] == golden["alembic_version"]
    assert [o[:3] for o in schema["objects"]] == [o[:3] for o in golden["objects"]]
    assert schema["objects"] == golden["objects"]
    assert _digest(schema) == golden["sha256"]


def test_the_version_table_holds_one_row_with_the_head(unmigrated_settings: Settings) -> None:
    _upgrade_with_alembic()
    schema = schema_of(unmigrated_settings.data_dir / unmigrated_settings.database_filename)
    assert len(schema["alembic_version"]) == 1
    assert schema["alembic_version"] == _golden()["alembic_version"]
    assert ("table", "alembic_version") in {(o[0], o[1]) for o in schema["objects"]}


@pytest.mark.parametrize("runner", RUNNERS)
def test_a_database_at_head_is_not_written(migrated_settings: Settings, runner: str) -> None:
    """Running the chain on a database that is at head leaves its bytes and its modification time as they were."""
    path = migrated_settings.data_dir / migrated_settings.database_filename
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    RUNNERS[runner]()
    after = (path.read_bytes(), path.stat().st_mtime_ns)
    assert after == before
    assert not list(path.parent.glob(f"{path.name}-*")), "a journal or WAL file was left behind"


def _write_golden() -> None:  # pragma: no cover - run by hand
    import os
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        os.environ["OPENARTIFACT_DATA_DIR"] = tmp
        os.environ["OPENARTIFACT_DATABASE_FILENAME"] = "golden.db"
        command.upgrade(alembic_config(), "head")
        schema = schema_of(Path(tmp) / "golden.db")
        shutil.rmtree(tmp, ignore_errors=True)
    GOLDEN.write_text(json.dumps({**schema, "sha256": _digest(schema)}, indent=1) + "\n")


if __name__ == "__main__":  # pragma: no cover
    _write_golden()
