"""The migration chains of distributions: the slot ``db.migrations`` and the runner that upgrades them (ADR-131, addendum 8).

Each distribution that has tables of its own contributes one :class:`Chain`: a directory of Alembic migrations (``env.py`` and
``versions/``), the name of its own version table, and the ``MetaData`` that describes its tables. The runner upgrades the chains one
after the other in dependency order: first by their ``order`` in the slot, and a chain always after the chains it ``needs``. Each
chain has its own version table, so one chain never sees the revisions of another and a database with several chains has several
version tables; the one of the first distribution keeps the name Alembic gives it, ``alembic_version``.

The rule of the chains: **a chain never rebuilds, renames or drops a table of another distribution's chain.** A table of another
chain may be read and referenced by a foreign key; changing it is the business of the chain that owns it. (A rebuild of a table
is what drops the views and the foreign keys that point at it, which is why the rule is not a matter of taste.)

The runner knows no distribution and no database: the directory of the chain carries the ``env.py`` that connects (it reads the
description of the chain from ``config.attributes``: ``target_metadata``, ``version_table`` and ``only_model_tables``).
Nothing is written to a database that is already at the head of every chain.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alembic.config import Config
from alembic.script import ScriptDirectory

from alembic import command
from openartifact_core.settings import SETTINGS_SLOT, EnvSettings

if TYPE_CHECKING:
    from openartifact_core.registry import Registry

logger = logging.getLogger(__name__)

MIGRATIONS_SLOT = "db.migrations"
#: The slots of this module with the sentence that describes each (the registry declares them).
SLOTS = {
    MIGRATIONS_SLOT: "the migration chains of the distributions: a directory, a version table and the metadata of their tables, upgraded in this order",
}


class MigrationError(Exception):
    """The chains cannot be run: two chains share a version table or a directory, or a chain needs one that is not there, or they need each other."""


@dataclass(frozen=True)
class Chain:
    """One chain of migrations: ``name`` (the key in the slot), the directory of its ``env.py`` and ``versions/``, its own
    ``version_table``, the ``metadata`` of its tables, and the names of the chains that have to be at head before it runs."""

    name: str
    script_location: Path
    version_table: str
    metadata: Any
    #: A chain that is not the first sees the tables of the others in the database: with this it leaves them alone.
    only_model_tables: bool = False
    needs: tuple[str, ...] = ()


def table_prefix(distribution: str) -> str:
    """The prefix every table of a chain has to start with: the name of its distribution, ``-`` as ``_``, and ``_``."""
    return distribution.replace("-", "_") + "_"


def _host_of(registry: Registry) -> str | None:
    """The distribution that marked its settings as the host's (ADR-131, addendum 11): the one whose tables keep their names."""
    for contribution in registry.contributions(SETTINGS_SLOT):
        if isinstance(contribution.value, EnvSettings) and contribution.value.host:
            return str(contribution.distribution)
    return None


def chains_of(registry: Registry) -> list[tuple[str, Chain]]:
    """``(distribution, chain)`` in the order they run: the order of the slot, each chain after the chains it needs.

    Raises :class:`MigrationError` for a value that is no :class:`Chain`, a chain of a distribution other than the host's that has
    a table not starting with ``<name>_`` (checked here, before anything runs), two chains with one version table or one directory, a
    need that is not contributed, and needs that go in a circle."""
    found: dict[str, tuple[str, Chain]] = {}
    for contribution in registry.contributions(MIGRATIONS_SLOT):
        if not isinstance(contribution.value, Chain):
            raise MigrationError(
                f"the migration chain {contribution.distribution}/{contribution.key} is no Chain"
            )
        found[contribution.value.name] = (contribution.distribution, contribution.value)
    host = _host_of(registry)
    for distribution, chain in found.values():
        if distribution == host:
            continue
        prefix = table_prefix(distribution)
        wrong = sorted(t for t in chain.metadata.tables if not t.startswith(prefix))
        if wrong:
            raise MigrationError(
                f"the chain {chain.name!r} of {distribution!r} has tables that do not start with {prefix!r}: {', '.join(wrong)}"
            )
    for field in ("version_table", "script_location"):
        seen: dict[object, str] = {}
        for name, (_, chain) in found.items():
            value = getattr(chain, field)
            if value in seen:
                raise MigrationError(
                    f"the chains {seen[value]!r} and {name!r} share the {field.replace('_', ' ')} {value}"
                )
            seen[value] = name
    ordered: list[tuple[str, Chain]] = []
    done: set[str] = set()
    visiting: list[str] = []

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            raise MigrationError(
                "migration chains need each other: " + " -> ".join([*visiting, name])
            )
        visiting.append(name)
        distribution, chain = found[name]
        for need in chain.needs:
            if need not in found:
                raise MigrationError(f"the chain {name!r} needs {need!r}, which is not contributed")
            visit(need)
        visiting.pop()
        done.add(name)
        ordered.append((distribution, chain))

    for name in found:
        visit(name)
    return ordered


def foreign_tables_of(registry: Registry, chain: Chain) -> frozenset[str]:
    """The names of the tables that belong to the other chains: their model tables and their version tables.

    The ``env.py`` of ``chain`` leaves them out when it compares its metadata with the database (``alembic check``, autogenerate),
    so a table of another chain is never reported as removed from this one."""
    names: set[str] = set()
    for _, other in chains_of(registry):
        if other.name != chain.name:
            names.update(other.metadata.tables)
            names.add(other.version_table)
    return frozenset(names)


def chain_head(chain: Chain) -> tuple[str, frozenset[str]] | None:
    """The head revision of the chain's scripts and every revision it knows; ``None`` when the directory has no revision."""
    script = ScriptDirectory.from_config(config_of(chain))
    head = script.get_current_head()
    if head is None:
        return None
    return head, frozenset(revision.revision for revision in script.walk_revisions())


def config_of(
    chain: Chain,
    config_file: Path | None = None,
    foreign_tables: frozenset[str] | None = None,
) -> Config:
    """The Alembic configuration of one chain: its directory, and its description for the ``env.py`` in ``attributes``.

    ``config_file`` is an ``.ini`` file for the logging of Alembic, which the ``env.py`` applies when there is one.
    ``foreign_tables`` (see :func:`foreign_tables_of`) is what the comparison of the chain with the database leaves out; without
    it the ``env.py`` of distribution 0 works it out itself when it compares."""
    config = Config(str(config_file) if config_file is not None else None)
    config.set_main_option("script_location", str(chain.script_location))
    config.attributes["target_metadata"] = chain.metadata
    config.attributes["version_table"] = chain.version_table
    config.attributes["only_model_tables"] = chain.only_model_tables
    if foreign_tables is not None:
        config.attributes["foreign_tables"] = foreign_tables
    return config


def upgrade_all(
    registry: Registry, revision: str = "head", *, config_file: Path | None = None
) -> list[str]:
    """Upgrade every chain of the slot to ``revision`` in order; the names of the chains that were run."""
    ran: list[str] = []
    for distribution, chain in chains_of(registry):
        logger.debug("migrating the chain %s/%s", distribution, chain.name)
        command.upgrade(config_of(chain, config_file, foreign_tables_of(registry, chain)), revision)
        ran.append(chain.name)
    return ran


def dependents_of(registry: Registry, name: str) -> list[str]:
    """The chains that need ``name``, directly or through others, in the order they run."""
    ordered = [chain for _, chain in chains_of(registry)]
    found = {name}
    for chain in ordered:  # dependency order: a chain's needs are seen before it
        if found & set(chain.needs):
            found.add(chain.name)
    return [chain.name for chain in ordered if chain.name in found - {name}]


def downgrade_all(
    registry: Registry, revision: str = "base", *, config_file: Path | None = None
) -> list[str]:
    """Downgrade every chain of the slot to ``revision`` in the reverse order of :func:`upgrade_all`: a chain is taken back before
    the chains it needs. The names of the chains that were run. (``revision`` is the same for every chain, so it is ``base`` in
    practice: the revisions of one chain mean nothing to another.)"""
    ran: list[str] = []
    for distribution, chain in reversed(chains_of(registry)):
        logger.debug("downgrading the chain %s/%s", distribution, chain.name)
        command.downgrade(
            config_of(chain, config_file, foreign_tables_of(registry, chain)), revision
        )
        ran.append(chain.name)
    return ran


def downgrade_chain(
    registry: Registry, name: str, revision: str, *, config_file: Path | None = None
) -> None:
    """Downgrade the one chain ``name`` to ``revision``. The chains that need it are not touched here: the caller has to have taken
    them back first (the command of the distribution refuses while one is not at its base)."""
    for _, chain in chains_of(registry):
        if chain.name == name:
            command.downgrade(
                config_of(chain, config_file, foreign_tables_of(registry, chain)), revision
            )
            return
    raise MigrationError(f"there is no migration chain {name!r}")
