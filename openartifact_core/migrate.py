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
import os
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import MetaData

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
    """The chains cannot be run: a value that is no chain, a field of a chain of the wrong kind, a table outside the prefix of its
    distribution, two chains that share a version table or a directory, a chain that needs one that is not there, chains that need
    each other, or a chain of a distribution other than the host's that failed while it ran. The sentence names the distribution.

    This is no refusal of a distribution (it is no :class:`~openartifact_core.contract.FailClosedError`): a half migrated schema is
    worse than no start, so the run stops and the start with it (ADR-131, addendum 8). :attr:`upgraded` names the chains that were
    upgraded before the run stopped, in order; empty when nothing was."""

    def __init__(self, message: str, *, upgraded: tuple[str, ...] = ()) -> None:
        super().__init__(message)
        self.upgraded = upgraded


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


def _wrong_field(chain: Chain) -> tuple[str, str] | None:
    """The first field of ``chain`` that is not of the kind the runner uses it as, with that kind; ``None`` when every one is."""
    checks = (
        ("name", isinstance(chain.name, str), "str"),
        ("script_location", isinstance(chain.script_location, (str, os.PathLike)), "path"),
        ("version_table", isinstance(chain.version_table, str), "str"),
        ("metadata", isinstance(chain.metadata, MetaData), "MetaData"),
        (
            "needs",
            isinstance(chain.needs, tuple) and all(isinstance(n, str) for n in chain.needs),
            "tuple of names",
        ),
    )
    return next(((field, kind) for field, ok, kind in checks if not ok), None)


def chains_of(registry: Registry, *, host: str | None = None) -> list[tuple[str, Chain]]:
    """``(distribution, chain)`` in the order they run: the order of the slot, each chain after the chains it needs.

    ``host`` is the name of the host's distribution when the caller knows it (the application does): its chain is the one whose
    tables keep their names, whatever another distribution claims in ``settings.env``. Without it the host is the first distribution
    there whose settings are marked ``host=True``.

    Raises :class:`MigrationError` for a value that is no :class:`Chain`, a chain of a distribution other than the host's with a
    field of the wrong kind or a table not starting with ``<name>_`` (checked here, before anything runs), two chains with one version
    table or one directory, a need that is not contributed, and needs that go in a circle."""
    if host is None:
        host = _host_of(registry)
    found: dict[str, tuple[str, Chain]] = {}
    for contribution in registry.contributions(MIGRATIONS_SLOT):
        if not isinstance(contribution.value, Chain):
            raise MigrationError(
                f"the migration chain {contribution.distribution}/{contribution.key} is no Chain"
            )
        if contribution.distribution != host and (bad := _wrong_field(contribution.value)):
            field, kind = bad
            raise MigrationError(
                f"the field {field!r} of the migration chain {contribution.distribution}/{contribution.key} is no {kind} "
                f"({type(getattr(contribution.value, field)).__name__})"
            )
        found[contribution.value.name] = (contribution.distribution, contribution.value)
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
                    f"the chains {seen[value]!r} and {name!r} share the {field.replace('_', ' ')} {value} "
                    f"(the chains of {found[seen[value]][0]!r} and {found[name][0]!r})"
                )
            seen[value] = name
    ordered: list[tuple[str, Chain]] = []
    done: set[str] = set()
    visiting: list[str] = []

    def visit(name: str) -> None:
        if name in done:
            return
        if name in visiting:
            owners = sorted({found[n][0] for n in visiting})
            raise MigrationError(
                "migration chains need each other: "
                + " -> ".join([*visiting, name])
                + f" (the chains of {', '.join(repr(o) for o in owners)})"
            )
        visiting.append(name)
        distribution, chain = found[name]
        for need in chain.needs:
            if need not in found:
                raise MigrationError(
                    f"the chain {name!r} needs {need!r}, which is not contributed (the chain of {distribution!r})"
                )
            visit(need)
        visiting.pop()
        done.add(name)
        ordered.append((distribution, chain))

    for name in found:
        visit(name)
    return ordered


def foreign_tables_of(
    registry: Registry, chain: Chain, *, host: str | None = None
) -> frozenset[str]:
    """The names of the tables that belong to the other chains: their model tables and their version tables.

    The ``env.py`` of ``chain`` leaves them out when it compares its metadata with the database (``alembic check``, autogenerate),
    so a table of another chain is never reported as removed from this one. ``host`` as in :func:`chains_of`."""
    names: set[str] = set()
    for _, other in chains_of(registry, host=host):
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
    registry: Registry,
    revision: str = "head",
    *,
    config_file: Path | None = None,
    host: str | None = None,
) -> list[str]:
    """Upgrade every chain of the slot to ``revision`` in order; the names of the chains that were run.

    The rules of the chains are checked before anything runs (:func:`chains_of`), so a :class:`MigrationError` from them means that no
    chain was upgraded. A chain of a distribution other than the host's that fails while it runs raises :class:`MigrationError` with
    the kind of the error and the chains upgraded before it (they stay upgraded; the failing chain stays at its last revision that
    went through; the chains after it do not run). A failure of the host's own chain passes on as it is. ``host`` as in
    :func:`chains_of`."""
    if host is None:
        host = _host_of(registry)
    ran: list[str] = []
    for distribution, chain in chains_of(registry, host=host):
        logger.debug("migrating the chain %s/%s", distribution, chain.name)
        try:
            command.upgrade(
                config_of(chain, config_file, foreign_tables_of(registry, chain, host=host)),
                revision,
            )
        except Exception as error:
            if distribution == host:
                raise
            logger.debug(
                "the migration chain %s/%s failed", distribution, chain.name, exc_info=True
            )
            raise MigrationError(
                f"the migration chain {chain.name!r} of {distribution!r} failed ({type(error).__name__})",
                upgraded=tuple(ran),
            ) from error
        ran.append(chain.name)
    return ran


def dependents_of(registry: Registry, name: str, *, host: str | None = None) -> list[str]:
    """The chains that need ``name``, directly or through others, in the order they run. ``host`` as in :func:`chains_of`."""
    ordered = [chain for _, chain in chains_of(registry, host=host)]
    found = {name}
    for chain in ordered:  # dependency order: a chain's needs are seen before it
        if found & set(chain.needs):
            found.add(chain.name)
    return [chain.name for chain in ordered if chain.name in found - {name}]


def downgrade_all(
    registry: Registry,
    revision: str = "base",
    *,
    config_file: Path | None = None,
    host: str | None = None,
) -> list[str]:
    """Downgrade every chain of the slot to ``revision`` in the reverse order of :func:`upgrade_all`: a chain is taken back before
    the chains it needs. The names of the chains that were run. (``revision`` is the same for every chain, so it is ``base`` in
    practice: the revisions of one chain mean nothing to another.) ``host`` as in :func:`chains_of`."""
    ran: list[str] = []
    for distribution, chain in reversed(chains_of(registry, host=host)):
        logger.debug("downgrading the chain %s/%s", distribution, chain.name)
        command.downgrade(
            config_of(chain, config_file, foreign_tables_of(registry, chain, host=host)),
            revision,
        )
        ran.append(chain.name)
    return ran


def downgrade_chain(
    registry: Registry,
    name: str,
    revision: str,
    *,
    config_file: Path | None = None,
    host: str | None = None,
) -> None:
    """Downgrade the one chain ``name`` to ``revision``. The chains that need it are not touched here: the caller has to have taken
    them back first (the command of the distribution refuses while one is not at its base). ``host`` as in :func:`chains_of`."""
    for _, chain in chains_of(registry, host=host):
        if chain.name == name:
            command.downgrade(
                config_of(chain, config_file, foreign_tables_of(registry, chain, host=host)),
                revision,
            )
            return
    raise MigrationError(f"there is no migration chain {name!r}")
