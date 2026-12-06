"""What the ``openartifact`` command checks before it starts the server, so that a mistake reads as a sentence (ADR-101).

Three things go wrong when the application is started by hand and are answered with a traceback or with nothing useful:

* the **data directory** cannot be written (card #295: ``startup_findings.directory_problem``),
* the **port** is taken (another OpenArtifact, another program),
* the **database** is not at the revision of the code (the migrations were not run after an update, or the file comes from a newer version).

All are checked in plain Python before uvicorn is started; a problem is a message and the exit code 2 (``cli.py``). Nothing here
changes behaviour that works today: a data directory without a database file is a new installation and passes (the application
creates the file), and where the migration scripts cannot be found (an install without the ``alembic`` directory) the database is not
judged. What is wrong without stopping the start is not checked here but found by the application itself and shown as a startup finding
(``startup_findings.py``). The Docker entrypoint migrates before it starts, so there the check always passes. The lock of the data directory (ADR-094) is
taken later, by the application itself; a second process for the same directory most likely fails on the port first, which is said here.
"""

from __future__ import annotations

import socket
import sqlite3
from collections.abc import Collection
from enum import StrEnum
from pathlib import Path
from typing import TYPE_CHECKING

from openartifact.config import Settings
from openartifact.startup_findings import directory_problem

if TYPE_CHECKING:
    from openartifact_core.registry import Registry

#: The ``alembic.ini`` of a checkout or of the image (``/app``): next to the package, else in the working directory
_INI_CANDIDATES = (
    Path(__file__).resolve().parent.parent / "alembic.ini",
    Path.cwd() / "alembic.ini",
)


class DatabaseState(StrEnum):
    """How the database file stands against the migrations of the code."""

    OK = "ok"  # at the head revision
    NEW = "new"  # no file yet: a new installation, the application creates it
    BEHIND = "behind"  # a revision of the code, but not the newest one (or a file no migration ever ran on)
    AHEAD = "ahead"  # a revision this code does not know: the file comes from a newer version
    UNKNOWN = "unknown"  # the migration scripts are not at hand: not judged


def port_in_use(host: str, port: int) -> bool:
    """Whether ``host:port`` cannot be bound right now. The test binds like the server does (``SO_REUSEADDR``) and lets go at once."""
    family = socket.AF_INET6 if ":" in host else socket.AF_INET
    with socket.socket(family, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return True
    return False


def current_revision(database: Path, table: str = "alembic_version") -> str | None:
    """The revision stored in the version table (``alembic_version``, the table of distribution 0, unless another chain's is named) of
    the SQLite file, ``None`` when there is none (no table, empty). Reads only."""
    uri = f"file:{database}?mode=ro"
    quoted = '"' + table.replace('"', '""') + '"'
    try:
        with sqlite3.connect(uri, uri=True) as connection:
            row = connection.execute(f"SELECT version_num FROM {quoted}").fetchone()
    except sqlite3.Error:
        return None
    return str(row[0]) if row else None


def code_revisions() -> tuple[str, Collection[str]] | None:
    """The head revision of the migrations of this code and every revision it knows, or ``None`` when the scripts are not found."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    for ini in _INI_CANDIDATES:
        if ini.is_file():
            config = Config(str(ini))
            config.set_main_option("script_location", str(ini.parent / "alembic"))
            script = ScriptDirectory.from_config(config)
            head = script.get_current_head()
            if head is None:
                return None
            return head, {revision.revision for revision in script.walk_revisions()}
    return None


def database_state(
    database: Path, head: str | None, known: Collection[str], table: str = "alembic_version"
) -> tuple[DatabaseState, str | None]:
    """The state of ``database`` and its revision. ``head`` and ``known`` come from :func:`code_revisions` (``None``: not judged);
    ``table`` is the version table of the chain they belong to."""
    if head is None:
        return DatabaseState.UNKNOWN, None
    if not database.is_file():
        return DatabaseState.NEW, None
    revision = current_revision(database, table)
    if revision == head:
        return DatabaseState.OK, revision
    if revision is None or revision in known:
        return DatabaseState.BEHIND, revision
    return DatabaseState.AHEAD, revision


def other_chains_problem(database: Path, registry: Registry | None = None) -> str | None:
    """The message for the first migration chain of another distribution that is not at its head, ``None`` when every one is (or
    there is none, or no file yet). Distribution 0's chain is judged by :func:`problem` as always; this only adds the others.
    Distribution 0 is the host, whatever another distribution claims in its settings. Scripts of a chain that cannot be read are a
    message that names the chain and the kind of the error, never its text."""
    from openartifact.distribution import NAME, build_core
    from openartifact_core.migrate import MigrationError, chain_head, chains_of

    if not database.is_file():
        return None
    cannot = "The migration chains of the installed distributions cannot be run"
    try:
        chains = chains_of(registry or build_core(discovery=True), host=NAME)
    except MigrationError as error:
        return f"{cannot}: {error}"
    for distribution, chain in chains:
        if chain.version_table == "alembic_version":
            continue
        try:
            found = chain_head(chain)
        except (
            Exception
        ) as error:  # the scripts of another distribution: anything may fail while they are read
            return f"{cannot}: the scripts of the migration chain {chain.name!r} of {distribution!r} cannot be read ({type(error).__name__})"
        if found is None:
            continue
        head, known = found
        state, revision = database_state(database, head, known, chain.version_table)
        if state is DatabaseState.BEHIND:
            return (
                f"The database is not up to date for the migration chain {chain.name!r} (revision {revision or 'none'}, expected {head}). "
                "Run: python -m openartifact.migrate"
            )
        if state is DatabaseState.AHEAD:
            return (
                f"The database comes from a newer version of the migration chain {chain.name!r} (revision {revision}, this version knows up to {head}). "
                "Update that distribution, or use a data directory of this version (OPENARTIFACT_DATA_DIR)."
            )
    return None


def problem(settings: Settings) -> str | None:
    """The message that says why the server cannot be started now, or ``None`` when it can. The data directory first (it cannot be
    written: nothing else matters), then an open start on the network, then the port, then the database. Everything that is wrong but
    does not stop the start is a finding (``startup_findings.py``), stored and shown by the application."""
    if message := directory_problem(settings):
        return message
    if message := settings.open_network_problem():
        return message
    if port_in_use(settings.host, settings.port):
        return (
            f"Port {settings.port} is already in use on {settings.host}. Another program (maybe another OpenArtifact) uses it. "
            "Stop it or set OPENARTIFACT_PORT to a free port."
        )
    found = code_revisions()
    head, known = found if found else (None, ())
    state, revision = database_state(settings.data_dir / settings.database_filename, head, known)
    if state is DatabaseState.BEHIND:
        shown = revision or "none"
        return f"The database is not up to date (revision {shown}, expected {head}). Run: alembic upgrade head"
    if state is DatabaseState.AHEAD:
        return (
            f"The database comes from a newer version of OpenArtifact (revision {revision}, this version knows up to {head}). "
            "Update OpenArtifact, or use a data directory of this version (OPENARTIFACT_DATA_DIR)."
        )
    if state is DatabaseState.OK:  # chain 0 is at head: every other chain has to be as well
        return other_chains_problem(settings.data_dir / settings.database_filename)
    return None
