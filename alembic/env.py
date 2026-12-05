"""Alembic environment: runs the migrations against the configured database file."""

from __future__ import annotations

import asyncio
from logging.config import fileConfig
from typing import Any

from alembic import context
from openartifact import models  # noqa: F401  (registers every table on Base.metadata)
from openartifact.config import Settings
from openartifact.database import Base, create_engine_for, ensure_auto_vacuum

config = context.config

if config.config_file_name is not None:
    fileConfig(
        config.config_file_name, disable_existing_loggers=False
    )  # keep the application loggers alive

# What makes this run one chain of the core (ADR-131, addendum 6): the runner of the core (``openartifact_core.migrate``) puts the
# description of the chain in ``config.attributes``. Without it (``alembic upgrade head`` on the command line) this is the chain of
# distribution 0: its models, its version table ``alembic_version``, and every table of the database is its own.
target_metadata = config.attributes.get("target_metadata", Base.metadata)
version_table: str = config.attributes.get("version_table", "alembic_version")
only_model_tables: bool = config.attributes.get("only_model_tables", False)
_foreign_tables: frozenset[str] | None = config.attributes.get("foreign_tables")


def foreign_tables() -> frozenset[str]:
    """The tables of the other chains (their model tables and version tables), which this chain leaves alone when it compares its
    metadata with the database. The runner passes them; on the command line (``alembic check``) they are worked out from the chains
    the installed distributions contribute, with distribution 0 as the host whatever another distribution claims in its settings.
    Only the comparison asks, so a plain upgrade never builds the registry."""
    global _foreign_tables
    if _foreign_tables is None:
        from openartifact.distribution import NAME, build_core
        from openartifact_core.migrate import chains_of

        names: set[str] = set()
        for _, other in chains_of(build_core(discovery=True), host=NAME):
            if other.version_table != version_table:
                names.update(other.metadata.tables)
                names.add(other.version_table)
        _foreign_tables = frozenset(names)
    return _foreign_tables


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """The FTS5 index of the handbook (``handbook_fts`` and the tables SQLite makes for it) is not a model: ``alembic check`` leaves it out.

    A chain that is not the first sees the tables of the others in the database; with ``only_model_tables`` a reflected table
    that is not in its own metadata is left out, so it is never reported as removed. The first chain keeps reporting what it
    dropped from its models, but never a table that belongs to another chain."""
    if type_ == "table" and (name or "").startswith("handbook_fts"):
        return False
    if type_ != "table" or not reflected or name in target_metadata.tables:
        return True
    return not (only_model_tables or name in foreign_tables())


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    Generates SQL scripts without connecting to the database.
    """
    settings = Settings()
    url = settings.database_url
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_object=include_object,
        version_table=version_table,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Any) -> None:
    """Run a single migration against the connection.

    Foreign keys are deliberately NOT enforced here (no ``PRAGMA foreign_keys``): migrations that
    rebuild or rename tables (0007, 0019, 0020) rely on SQLite not cascading while they do.
    """
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        include_object=include_object,
        version_table=version_table,
    )

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """Connect with an engine of the configured database and run all pending migrations."""
    settings = Settings()
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    ensure_auto_vacuum(
        settings.data_dir / settings.database_filename
    )  # before anything else uses the file
    engine = create_engine_for(settings, pragmas=False)

    try:
        async with engine.connect() as connection:
            await connection.run_sync(do_run_migrations)
    finally:
        await engine.dispose()  # also when a migration refuses (a downgrade that would lose data)


def run_migrations_online() -> None:
    """Run migrations in 'online' mode (the async engine is driven by asyncio)."""
    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
