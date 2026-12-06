"""The migration chains of the core (ADR-131, addendum 8): the order, the refusals, and a second chain with its own version table
that runs after the chain of distribution 0 and leaves its tables alone. The second chain is made in a temporary directory by
the test and is never shipped."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from sqlalchemy import Column, ForeignKey, MetaData, String, Table

from openartifact.config import Settings
from openartifact.distribution import build_core
from openartifact.migrations import CONFIG_FILE, SCRIPT_LOCATION
from openartifact_core import (
    MIGRATIONS_SLOT,
    Chain,
    Distribution,
    DistributionContext,
    MigrationError,
    new_registry,
    upgrade_all,
)
from openartifact_core.loader import load
from openartifact_core.migrate import chains_of
from tests.test_migration_golden import _golden, schema_of

ENV_PY = f"""from runpy import run_path

# the env.py of distribution 0 is parametrised by the description of the chain: this chain borrows it
run_path({str(SCRIPT_LOCATION / "env.py")!r})
"""

REVISION = '''"""extra 0001: a table of its own that points at a table of distribution 0."""

import sqlalchemy as sa
from alembic import op

revision = "x0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "extra_notes",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("extra_notes")
'''


def _extra_chain(root: Path, **changes: object) -> Chain:
    (root / "versions").mkdir(parents=True)
    (root / "env.py").write_text(ENV_PY)
    (root / "versions" / "x0001_extra.py").write_text(REVISION)
    metadata = MetaData()
    # only the column of the foreign key: the metadata of this chain does not know the tables of distribution 0
    Table(
        "extra_notes",
        metadata,
        Column("id", String(36), primary_key=True),
        Column("task_id", String(36), ForeignKey("tasks.id", ondelete="CASCADE"), nullable=False),
    )
    Table("tasks", MetaData(), Column("id", String(36), primary_key=True))
    values: dict[str, object] = {
        "name": "extra",
        "script_location": root,
        "version_table": "alembic_version_extra",
        "metadata": metadata,
        "only_model_tables": True,
        "needs": ("openartifact",),
    }
    return Chain(**{**values, **changes})  # type: ignore[arg-type]


def _registry(chain: Chain):  # type: ignore[no-untyped-def]
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(MIGRATIONS_SLOT, chain.name, chain, order=200)

    from openartifact.distribution import DISTRIBUTION

    registry = new_registry()
    load(registry, [DISTRIBUTION, Distribution("extra", "0.0", register, needs=("openartifact",))])
    return registry


def test_distribution_0_contributes_its_chain_as_the_first() -> None:
    chains = chains_of(build_core())
    assert [(d, c.name) for d, c in chains] == [("openartifact", "openartifact")]
    chain = chains[0][1]
    assert chain.version_table == "alembic_version"
    assert chain.script_location == SCRIPT_LOCATION
    assert chain.only_model_tables is False
    assert (SCRIPT_LOCATION / "env.py").is_file() and CONFIG_FILE.is_file()


def test_a_second_chain_runs_after_the_first_and_leaves_its_tables_alone(
    unmigrated_settings: Settings, tmp_path: Path
) -> None:
    path = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    registry = _registry(_extra_chain(tmp_path / "extra"))
    assert upgrade_all(registry, config_file=CONFIG_FILE) == ["openartifact", "extra"]
    after = schema_of(path)
    with sqlite3.connect(path) as conn:
        extra_version = conn.execute("SELECT version_num FROM alembic_version_extra").fetchall()
    assert extra_version == [("x0001",)]
    assert after["alembic_version"] == [
        ["0105"]
    ]  # the version table of distribution 0 has no second row

    # nothing of distribution 0 changed: every object of the golden schema is there as it was; only the second chain's are added
    golden = {tuple(o) for o in _golden()["objects"]}
    now = {tuple(o) for o in after["objects"]}
    assert golden <= now
    assert {o[1] for o in now - golden if o[0] == "table"} == {
        "alembic_version_extra",
        "extra_notes",
    }
    assert {o[2] for o in now - golden} <= {"alembic_version_extra", "extra_notes"}


def test_the_second_chain_at_head_writes_nothing(
    unmigrated_settings: Settings, tmp_path: Path
) -> None:
    path = unmigrated_settings.data_dir / unmigrated_settings.database_filename
    registry = _registry(_extra_chain(tmp_path / "extra"))
    upgrade_all(registry, config_file=CONFIG_FILE)
    before = (path.read_bytes(), path.stat().st_mtime_ns)
    upgrade_all(registry, config_file=CONFIG_FILE)
    assert (path.read_bytes(), path.stat().st_mtime_ns) == before


def test_a_chain_that_needs_one_that_is_not_there_is_refused(tmp_path: Path) -> None:
    registry = _registry(_extra_chain(tmp_path / "extra", needs=("missing",)))
    with pytest.raises(MigrationError, match=r"'extra' needs 'missing', which is not contributed"):
        chains_of(registry)


def test_chains_with_one_version_table_are_refused(tmp_path: Path) -> None:
    registry = _registry(_extra_chain(tmp_path / "extra", version_table="alembic_version"))
    with pytest.raises(MigrationError, match=r"share the version table alembic_version"):
        chains_of(registry)


def test_a_value_that_is_no_chain_is_refused() -> None:
    def register(ctx: DistributionContext) -> None:
        ctx.contribute(MIGRATIONS_SLOT, "odd", "not a chain", order=200)

    from openartifact.distribution import DISTRIBUTION

    registry = new_registry()
    load(registry, [DISTRIBUTION, Distribution("odd", "0.0", register, needs=("openartifact",))])
    with pytest.raises(MigrationError, match=r"odd/odd is no Chain"):
        chains_of(registry)


def test_chains_that_need_each_other_are_refused(tmp_path: Path) -> None:
    first = Chain("a", tmp_path / "a", "va", MetaData(), needs=("b",))
    second = Chain("b", tmp_path / "b", "vb", MetaData(), needs=("a",))

    def register(ctx: DistributionContext) -> None:
        ctx.contribute(MIGRATIONS_SLOT, "a", first, order=100)
        ctx.contribute(MIGRATIONS_SLOT, "b", second, order=200)

    registry = new_registry()
    load(registry, [Distribution("pair", "0.0", register)])
    with pytest.raises(MigrationError, match=r"need each other: a -> b -> a"):
        chains_of(registry)


def test_the_chain_of_distribution_0_is_found_in_the_working_directory_when_the_package_is_installed_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """In the image the package sits in site-packages and alembic.ini + alembic/ in /app, the working directory: the chain must be
    taken from there (a path beside the package would point at site-packages/alembic, the library)."""
    import importlib

    import openartifact.migrations as migrations

    (tmp_path / "alembic").mkdir()
    (tmp_path / "alembic" / "env.py").write_text("")
    (tmp_path / "alembic.ini").write_text("")
    monkeypatch.chdir(tmp_path)
    try:
        reloaded = importlib.reload(migrations)
        assert tmp_path / "alembic" == reloaded.SCRIPT_LOCATION
        assert tmp_path / "alembic.ini" == reloaded.CONFIG_FILE
    finally:
        monkeypatch.undo()
        importlib.reload(migrations)
    assert (
        Path(migrations.__file__).resolve().parent.parent / "alembic" == migrations.SCRIPT_LOCATION
    )
